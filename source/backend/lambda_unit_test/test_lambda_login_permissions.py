#  Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
#  SPDX-License-Identifier: Apache-2.0

"""Unit tests for GET /login/permissions (lambda_login_permissions)."""

import json
import unittest
from unittest import mock

import boto3
from moto import mock_aws

import test_common_utils
from test_common_utils import default_mock_os_environ

ROLES_TABLE = 'cmf-unittest-roles'
POLICIES_TABLE = 'cmf-unittest-policies'
DEFAULT_POLICIES = '../../lambda_functions/lambda_defaultschema/default_policies.json'


def _event(groups, include_groups=True):
    claims = {'email': 'user@example.com', 'cognito:username': 'user'}
    if include_groups:
        claims['cognito:groups'] = groups
    return {
        'httpMethod': 'GET',
        'requestContext': {'requestId': 'req-1', 'authorizer': {'claims': claims}},
    }



def _expected_access(*policies):
    """Independent oracle for the tests: a flag is granted if any policy
    grants it; attribute names are combined. Not merge_entity_access."""
    out = {}
    for policy in policies:
        for entity in policy['entity_access']:
            cur = out.setdefault(entity['schema_name'], {
                'create': False, 'read': False, 'update': False, 'delete': False, 'attributes': []})
            for flag in ('create', 'read', 'update', 'delete'):
                cur[flag] = cur[flag] or bool(entity.get(flag))
            for attr in entity.get('attributes') or []:
                if attr not in cur['attributes']:
                    cur['attributes'].append(attr)
    return json.loads(json.dumps(out))


@mock.patch.dict('os.environ', default_mock_os_environ)
@mock_aws
class LambdaLoginPermissionsTest(unittest.TestCase):

    @mock.patch.dict('os.environ', default_mock_os_environ)
    def setUp(self):
        import policy
        policy.clear_roles_cache()
        self.ddb_client = boto3.client('dynamodb')
        test_common_utils.create_and_populate_roles(self.ddb_client, ROLES_TABLE)
        test_common_utils.create_and_populate_policies(
            self.ddb_client, POLICIES_TABLE, data_file_name=DEFAULT_POLICIES)
        self.policies = {
            p['policy_id']: p for p in
            boto3.resource('dynamodb').Table(POLICIES_TABLE).scan()['Items']
        }

    def _call(self, event):
        import lambda_login_permissions
        response = lambda_login_permissions.lambda_handler(event, None)
        return response['statusCode'], json.loads(response['body']), response['headers']

    def test_readonly_user_gets_literal_readonly_access(self):
        read_only = {'create': False, 'read': True, 'update': False, 'delete': False, 'attributes': []}
        status, body, _ = self._call(_event('[readonly]'))
        self.assertEqual(200, status)
        self.assertEqual({
            'application': read_only,
            'wave': read_only,
            'server': read_only,
            'pipeline': read_only,
            'pipeline_template': read_only,
            'pipeline_template_task': read_only,
            'task_execution': read_only,
        }, body)

    def test_bracketed_multi_group_claim(self):
        status, body, _ = self._call(_event('[readonly orchestrator]'))
        self.assertEqual(200, status)
        # orchestrator grants full access to application; readonly adds nothing
        self.assertEqual({'create': True, 'read': True, 'update': True, 'delete': True},
                         {k: v for k, v in body['application'].items() if k != 'attributes'})
        self.assertIn({'attr_type': 'application', 'attr_name': 'app_name'}, body['application']['attributes'])
        # readonly is the only source of pipeline_template_task
        self.assertTrue(body['pipeline_template_task']['read'])

    def test_roles_scan_is_paginated(self):
        import policy
        auth = policy.MFAuth()
        first = {'Items': [{'role_id': '8', 'groups': [{'group_name': 'other'}], 'policies': [{'policy_id': '1'}]}],
                 'LastEvaluatedKey': {'role_id': '8'}}
        second = {'Items': [{'role_id': '9', 'groups': [{'group_name': 'late'}], 'policies': [{'policy_id': '2'}]}]}
        with mock.patch.object(auth.role_table, 'scan', side_effect=[first, second]) as scan:
            access = auth.get_entity_access_for_groups('late')
        self.assertEqual(2, scan.call_count)
        self.assertEqual({'application', 'wave', 'server', 'pipeline', 'pipeline_template',
                          'pipeline_template_task', 'task_execution'}, set(access))

    def test_readonly_user_gets_only_readonly_policy(self):
        status, body, headers = self._call(_event('[readonly]'))
        self.assertEqual(200, status)
        self.assertIn('Access-Control-Allow-Origin', headers)
        self.assertEqual(_expected_access(self.policies['2']), body)
        self.assertTrue(body)
        for access in body.values():
            self.assertFalse(access['create'] or access['update'] or access['delete'])

    def test_multiple_groups_are_merged(self):
        status, body, _ = self._call(_event('readonly,orchestrator'))
        self.assertEqual(200, status)
        self.assertEqual(_expected_access(self.policies['2'], self.policies['3']), body)

    def test_admin_user_gets_administrator_policy(self):
        status, body, _ = self._call(_event(['admin']))
        self.assertEqual(200, status)
        self.assertEqual(_expected_access(self.policies['1']), body)

    def test_group_without_role_gets_empty_access(self):
        self.assertEqual((200, {}), self._call(_event('nobody'))[:2])

    def test_substring_group_gets_empty_access(self):
        self.assertEqual((200, {}), self._call(_event('readonlyExtended'))[:2])

    def test_user_with_no_groups_gets_empty_access(self):
        self.assertEqual((200, {}), self._call(_event(None, include_groups=False))[:2])

    def test_role_pointing_at_missing_policy_is_ignored(self):
        boto3.resource('dynamodb').Table(ROLES_TABLE).put_item(Item={
            'role_id': '9', 'role_name': 'Dangling',
            'groups': [{'group_name': 'dangling'}], 'policies': [{'policy_id': '404'}]})
        self.assertEqual((200, {}), self._call(_event('dangling'))[:2])

    def test_missing_authorizer_claims_is_forbidden(self):
        import lambda_login_permissions
        for event in ({'httpMethod': 'GET'},
                      {'httpMethod': 'GET', 'requestContext': {'requestId': 'r'}},
                      {'httpMethod': 'GET', 'requestContext': {'authorizer': {}}}):
            response = lambda_login_permissions.lambda_handler(event, None)
            self.assertEqual(403, response['statusCode'])

    def test_table_error_returns_500_without_detail(self):
        import lambda_login_permissions
        with mock.patch('policy.MFAuth.get_entity_access_for_groups', side_effect=Exception('secret detail')):
            response = lambda_login_permissions.lambda_handler(_event('readonly'), None)
        self.assertEqual(500, response['statusCode'])
        self.assertNotIn('secret detail', response['body'])
