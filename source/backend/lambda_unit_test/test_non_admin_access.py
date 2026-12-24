#  Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
#  SPDX-License-Identifier: Apache-2.0

"""Unit tests for console access by users outside the admin group.

Every console page is rendered from the schema, so a user whose Cognito group
is mapped to a CMF role must be able to read it, through both the Admin API
authorizer and the schema Lambda's own check. Everything else on the Admin
API (roles, policies, users, groups, schema changes) stays admin-only.
"""

import json
import unittest
from unittest import mock

import boto3
from moto import mock_aws

import test_common_utils
from test_common_utils import default_mock_os_environ

mock_os_environ = {
    **default_mock_os_environ,
    'userpool': 'testuserpool',
    'clientid': 'testclientid',
}

ROLES_TABLE = 'cmf-unittest-roles'
POLICIES_TABLE = 'cmf-unittest-policies'
SCHEMA_TABLE = 'cmf-unittest-schema'


def _custom_authorizer_event(method, groups, path_parameters=None):
    """Admin API event as delivered after the CUSTOM (Lambda) authorizer."""
    return {
        'httpMethod': method,
        'pathParameters': path_parameters,
        'requestContext': {
            'requestId': 'req-1',
            'authorizer': {'cognito:groups': groups, 'email': 'user@example.com'},
        },
    }


class MergeEntityAccessTest(unittest.TestCase):

    def test_no_policies(self):
        from policy import merge_entity_access
        self.assertEqual({}, merge_entity_access([]))

    def test_policy_without_entity_access(self):
        from policy import merge_entity_access
        self.assertEqual({}, merge_entity_access([{'policy_id': '9'}]))

    def test_single_policy_missing_flags_default_to_false(self):
        from policy import merge_entity_access
        result = merge_entity_access([
            {'entity_access': [{'schema_name': 'wave', 'read': True}]}
        ])
        self.assertEqual(
            {'wave': {'create': False, 'read': True, 'update': False, 'delete': False, 'attributes': []}},
            result)

    def test_flags_are_ored_across_policies(self):
        from policy import merge_entity_access
        result = merge_entity_access([
            {'entity_access': [{'schema_name': 'app', 'create': False, 'read': True,
                                'update': False, 'delete': False}]},
            {'entity_access': [{'schema_name': 'app', 'create': True, 'read': False,
                                'update': False, 'delete': True}]},
        ])
        self.assertEqual(
            {'create': True, 'read': True, 'update': False, 'delete': True, 'attributes': []},
            result['app'])

    def test_true_is_never_downgraded(self):
        from policy import merge_entity_access
        result = merge_entity_access([
            {'entity_access': [{'schema_name': 'app', 'update': True}]},
            {'entity_access': [{'schema_name': 'app', 'update': False}]},
        ])
        self.assertTrue(result['app']['update'])

    def test_attributes_are_unioned_without_duplicates(self):
        from policy import merge_entity_access
        name = {'attr_name': 'app_name', 'attr_type': 'application'}
        owner = {'attr_name': 'app_owner', 'attr_type': 'application'}
        result = merge_entity_access([
            {'entity_access': [{'schema_name': 'app', 'attributes': [name]}]},
            {'entity_access': [{'schema_name': 'app', 'attributes': [name, owner]}]},
        ])
        self.assertEqual([name, owner], result['app']['attributes'])

    def test_separate_schemas_are_kept_apart(self):
        from policy import merge_entity_access
        result = merge_entity_access([
            {'entity_access': [{'schema_name': 'app', 'read': True},
                               {'schema_name': 'server', 'delete': True}]},
        ])
        self.assertEqual({'app', 'server'}, set(result))
        self.assertFalse(result['app']['delete'])
        self.assertFalse(result['server']['read'])

    def test_merge_does_not_mutate_input(self):
        from policy import merge_entity_access
        attrs = [{'attr_name': 'a', 'attr_type': 'app'}]
        policies = [
            {'entity_access': [{'schema_name': 'app', 'attributes': attrs}]},
            {'entity_access': [{'schema_name': 'app', 'attributes': [{'attr_name': 'b', 'attr_type': 'app'}]}]},
        ]
        merge_entity_access(policies)
        self.assertEqual([{'attr_name': 'a', 'attr_type': 'app'}], attrs)


class IsSchemaReadRequestTest(unittest.TestCase):

    def test_schema_paths(self):
        from policy import is_schema_read_request
        self.assertTrue(is_schema_read_request('GET', '/admin/schema'))
        self.assertTrue(is_schema_read_request('GET', '/admin/schema/app'))
        self.assertTrue(is_schema_read_request('GET', '/admin/schema/app/'))

    def test_other_methods_and_paths(self):
        from policy import is_schema_read_request
        for method, path in [
            ('PUT', '/admin/schema/app'),
            ('POST', '/admin/schema/app'),
            ('DELETE', '/admin/schema/app'),
            ('GET', '/admin/role'),
            ('GET', '/admin/policy'),
            ('GET', '/admin/users'),
            ('GET', '/admin/groups'),
            ('GET', '/admin/schemas'),
            ('GET', '/admin/schema/app/extra'),
            ('GET', '/admin/schemaX'),
            ('GET', ''),
            ('GET', None),
        ]:
            self.assertFalse(is_schema_read_request(method, path), f'{method} {path}')


@mock.patch.dict('os.environ', mock_os_environ)
@mock_aws
class AdminAuthorizerSchemaReadTest(unittest.TestCase):

    @mock.patch.dict('os.environ', mock_os_environ)
    def setUp(self):
        from policy import MFAuth, AuthPolicy, clear_roles_cache
        clear_roles_cache()
        self.ddb_client = boto3.client('dynamodb')
        test_common_utils.create_and_populate_roles(self.ddb_client, ROLES_TABLE)
        self.auth = MFAuth()
        self.policy = AuthPolicy('principal', '111122223333')
        self.policy.rest_api_id = 'api'
        self.policy.region = 'us-east-1'
        self.policy.policy = 'prod'

    def _decide(self, group, method, path):
        self.auth.add_methods_for_admin_api('admin', group, 'user@example.com', self.policy, method, path)
        return len(self.policy.allow_methods), len(self.policy.deny_methods)

    def test_role_user_can_read_schema_list(self):
        self.assertEqual((1, 0), self._decide(['readonly'], 'GET', '/admin/schema'))

    def test_role_user_can_read_named_schema(self):
        self.assertEqual((1, 0), self._decide(['readonly'], 'GET', '/admin/schema/app'))
        self.assertTrue(self.policy.allow_methods[0]['resourceArn'].endswith('/prod/GET/admin/schema/app'))

    def test_role_user_cannot_change_schema(self):
        for method in ('PUT', 'POST', 'DELETE'):
            self.policy.allow_methods, self.policy.deny_methods = [], []
            self.assertEqual((0, 1), self._decide(['readonly'], method, '/admin/schema/app'), method)

    def test_role_user_cannot_read_roles_policies_users_groups(self):
        for path in ('/admin/role', '/admin/role/1', '/admin/policy', '/admin/policy/1',
                     '/admin/users', '/admin/groups'):
            self.policy.allow_methods, self.policy.deny_methods = [], []
            self.assertEqual((0, 1), self._decide(['readonly'], 'GET', path), path)

    def test_group_without_role_cannot_read_schema(self):
        self.assertEqual((0, 1), self._decide(['nobody'], 'GET', '/admin/schema'))

    def test_group_name_substring_does_not_match_role(self):
        self.assertEqual((0, 1), self._decide(['readonlyExtended'], 'GET', '/admin/schema'))
        self.policy.allow_methods, self.policy.deny_methods = [], []
        self.assertEqual((0, 1), self._decide(['read'], 'GET', '/admin/schema'))

    def test_empty_group_list_denied(self):
        self.assertEqual((0, 1), self._decide([], 'GET', '/admin/schema'))

    def test_admin_still_allowed_everywhere(self):
        self.assertEqual((1, 0), self._decide(['admin'], 'GET', '/admin/role'))

    def test_roles_table_error_fails_closed(self):
        with mock.patch.object(self.auth.role_table, 'scan', side_effect=Exception('boom')):
            self.assertEqual((0, 1), self._decide(['readonly'], 'GET', '/admin/schema'))

    def test_roles_scan_is_paginated(self):
        first = {'Items': [{'role_id': '8', 'groups': [{'group_name': 'other'}], 'policies': []}],
                 'LastEvaluatedKey': {'role_id': '8'}}
        second = {'Items': [{'role_id': '9', 'groups': [{'group_name': 'late'}], 'policies': []}]}
        with mock.patch.object(self.auth.role_table, 'scan', side_effect=[first, second]):
            self.assertTrue(self.auth.user_has_cmf_role(['late']))


@mock.patch.dict('os.environ', mock_os_environ)
@mock_aws
class CallerHasCmfRoleTest(unittest.TestCase):

    @mock.patch.dict('os.environ', mock_os_environ)
    def setUp(self):
        import cmf_utils
        cmf_utils.clear_roles_cache()
        self.ddb_client = boto3.client('dynamodb')
        test_common_utils.create_and_populate_roles(self.ddb_client, ROLES_TABLE)

    def test_role_group_via_custom_authorizer(self):
        import cmf_utils
        self.assertTrue(cmf_utils.caller_has_cmf_role(_custom_authorizer_event('GET', 'readonly')))

    def test_role_group_via_cognito_claims(self):
        import cmf_utils
        event = {'requestContext': {'authorizer': {'claims': {'cognito:groups': '[other readonly]'}}}}
        self.assertTrue(cmf_utils.caller_has_cmf_role(event))

    def test_group_without_role(self):
        import cmf_utils
        self.assertFalse(cmf_utils.caller_has_cmf_role(_custom_authorizer_event('GET', 'nobody')))

    def test_substring_group_does_not_match(self):
        import cmf_utils
        self.assertFalse(cmf_utils.caller_has_cmf_role(_custom_authorizer_event('GET', 'readonlyExtended')))

    def test_no_groups(self):
        import cmf_utils
        self.assertFalse(cmf_utils.caller_has_cmf_role(_custom_authorizer_event('GET', '')))

    def test_no_authorizer_context_fails_closed(self):
        import cmf_utils
        self.assertFalse(cmf_utils.caller_has_cmf_role({'requestContext': {'requestId': 'r'}}))
        self.assertFalse(cmf_utils.caller_has_cmf_role({}))

    def test_missing_roles_table_fails_closed(self):
        import cmf_utils
        self.ddb_client.delete_table(TableName=ROLES_TABLE)
        self.assertFalse(cmf_utils.caller_has_cmf_role(_custom_authorizer_event('GET', 'readonly')))


@mock.patch.dict('os.environ', mock_os_environ)
@mock_aws
class SchemaLambdaNonAdminTest(unittest.TestCase):

    @mock.patch.dict('os.environ', mock_os_environ)
    def setUp(self):
        import cmf_utils
        cmf_utils.clear_roles_cache()
        self.ddb_client = boto3.client('dynamodb')
        test_common_utils.create_and_populate_roles(self.ddb_client, ROLES_TABLE)
        test_common_utils.create_and_populate_schemas(self.ddb_client, SCHEMA_TABLE)

    def test_role_user_can_list_schemas(self):
        import lambda_schema
        response = lambda_schema.lambda_handler(_custom_authorizer_event('GET', 'readonly'), None)
        self.assertNotEqual(403, response.get('statusCode'))
        names = {s['schema_name'] for s in json.loads(response['body'])}
        self.assertIn('app', names)

    def test_role_user_can_get_named_schema(self):
        import lambda_schema
        response = lambda_schema.lambda_handler(
            _custom_authorizer_event('GET', 'readonly', {'schema_name': 'application'}), None)
        self.assertNotEqual(403, response.get('statusCode'))
        self.assertEqual('app', json.loads(response['body'])['schema_name'])

    def test_role_user_cannot_change_schema(self):
        import lambda_schema
        for method in ('PUT', 'POST', 'DELETE'):
            response = lambda_schema.lambda_handler(
                _custom_authorizer_event(method, 'readonly', {'schema_name': 'app'}), None)
            self.assertEqual(403, response['statusCode'], method)

    def test_user_without_role_cannot_read_schema(self):
        import lambda_schema
        response = lambda_schema.lambda_handler(_custom_authorizer_event('GET', 'nobody'), None)
        self.assertEqual(403, response['statusCode'])

    def test_substring_group_cannot_read_schema(self):
        import lambda_schema
        response = lambda_schema.lambda_handler(_custom_authorizer_event('GET', 'readonlyExtended'), None)
        self.assertEqual(403, response['statusCode'])


@mock.patch.dict('os.environ', mock_os_environ)
@mock_aws
class RolesCacheTest(unittest.TestCase):
    """The roles table read is reused for a short time per warm container."""

    @mock.patch.dict('os.environ', mock_os_environ)
    def setUp(self):
        import cmf_utils
        import policy
        cmf_utils.clear_roles_cache()
        policy.clear_roles_cache()
        self.ddb_client = boto3.client('dynamodb')
        test_common_utils.create_and_populate_roles(self.ddb_client, ROLES_TABLE)
        self.roles = boto3.resource('dynamodb').Table(ROLES_TABLE)

    def _add_role(self, group_name):
        self.roles.put_item(Item={'role_id': '99', 'role_name': 'Late',
                                  'groups': [{'group_name': group_name}], 'policies': []})

    def test_authorizer_cache_reused_until_ttl_then_refreshed(self):
        import policy
        auth = policy.MFAuth()
        with mock.patch('policy.time.monotonic', return_value=1000.0):
            self.assertFalse(auth.user_has_cmf_role(['late']))
        self._add_role('late')
        with mock.patch('policy.time.monotonic', return_value=1000.0 + policy.ROLES_CACHE_TTL_SECONDS - 1):
            self.assertFalse(auth.user_has_cmf_role(['late']), 'still served from cache')
        with mock.patch('policy.time.monotonic', return_value=1000.0 + policy.ROLES_CACHE_TTL_SECONDS):
            self.assertTrue(auth.user_has_cmf_role(['late']), 'refreshed after the TTL')

    def test_authorizer_read_error_is_not_cached(self):
        import policy
        auth = policy.MFAuth()
        with mock.patch.object(auth.role_table, 'scan', side_effect=Exception('boom')):
            self.assertFalse(auth.user_has_cmf_role(['readonly']))
        self.assertTrue(auth.user_has_cmf_role(['readonly']))

    def test_authorizer_cache_saves_scans(self):
        import policy
        auth = policy.MFAuth()
        with mock.patch.object(auth.role_table, 'scan', wraps=auth.role_table.scan) as scan:
            for _ in range(5):
                self.assertTrue(auth.user_has_cmf_role(['readonly']))
        self.assertEqual(1, scan.call_count)

    def test_lambda_cache_reused_until_ttl_then_refreshed(self):
        import cmf_utils
        event = _custom_authorizer_event('GET', 'late')
        with mock.patch('cmf_utils.time.monotonic', return_value=500.0):
            self.assertFalse(cmf_utils.caller_has_cmf_role(event))
        self._add_role('late')
        with mock.patch('cmf_utils.time.monotonic', return_value=500.0 + cmf_utils.ROLES_CACHE_TTL_SECONDS - 1):
            self.assertFalse(cmf_utils.caller_has_cmf_role(event), 'still served from cache')
        with mock.patch('cmf_utils.time.monotonic', return_value=500.0 + cmf_utils.ROLES_CACHE_TTL_SECONDS):
            self.assertTrue(cmf_utils.caller_has_cmf_role(event), 'refreshed after the TTL')

    def test_lambda_read_error_is_not_cached(self):
        import cmf_utils
        event = _custom_authorizer_event('GET', 'readonly')
        self.ddb_client.delete_table(TableName=ROLES_TABLE)
        self.assertFalse(cmf_utils.caller_has_cmf_role(event))
        test_common_utils.create_and_populate_roles(self.ddb_client, ROLES_TABLE)
        self.assertTrue(cmf_utils.caller_has_cmf_role(event))
