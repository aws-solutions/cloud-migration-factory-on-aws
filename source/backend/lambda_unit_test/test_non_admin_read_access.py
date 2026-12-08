#  Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
#  SPDX-License-Identifier: Apache-2.0

"""Unit tests for read-only Admin API access by non-admin Cognito groups.

The web console calls GET /admin/schema, /admin/schema/{schema_name},
/admin/role, /admin/policy and /login/groups when it loads, for every user.
Users outside the admin group must be able to make those reads, otherwise the
console fails to load for them. Every other Admin API method and path must
remain restricted to the admin group.
"""

import logging
import sys
from pathlib import Path
from unittest import TestCase, mock

import test_common_utils
from test_common_utils import default_mock_os_environ

file = Path(__file__).resolve()
package_root_directory = file.parents[1]
sys.path.append(str(package_root_directory))
sys.path.append(str(package_root_directory) + '/lambda_layers/lambda_layer_policy/python/')

logging.basicConfig(level=logging.INFO)

mock_os_environ = {
    **default_mock_os_environ,
    'userpool': 'testuserpool',
    'clientid': 'testclientid'
}

NON_ADMIN_GROUPS = ['operator']


@mock.patch.dict('os.environ', mock_os_environ)
class AuthorizerReadOnlyAdminApiTest(TestCase):

    @mock.patch.dict('os.environ', mock_os_environ)
    def setUp(self) -> None:
        from lambda_layers.lambda_layer_policy.python.policy import MFAuth
        self.auth = MFAuth()
        self.email = 'operator@example.com'

    def _policy(self):
        from lambda_layers.lambda_layer_policy.python.policy import AuthPolicy
        return AuthPolicy('test_principal_id', 'test_account_id')

    def _evaluate(self, group, method, path):
        policy = self._policy()
        self.auth.add_methods_for_admin_api('admin', group, self.email, policy, method, path)
        return policy

    def test_non_admin_group_can_read_console_resources(self):
        for path in ['/admin/schema', '/admin/schema/server', '/admin/role', '/admin/policy']:
            with self.subTest(path=path):
                policy = self._evaluate(NON_ADMIN_GROUPS, 'GET', path)
                self.assertEqual(1, len(policy.allow_methods))
                self.assertEqual(0, len(policy.deny_methods))
                self.assertTrue(policy.allow_methods[0]['resourceArn'].endswith('/GET' + path))

    def test_non_admin_group_cannot_write_console_resources(self):
        for method in ['PUT', 'POST', 'DELETE']:
            for path in ['/admin/schema/server', '/admin/role', '/admin/policy']:
                with self.subTest(method=method, path=path):
                    policy = self._evaluate(NON_ADMIN_GROUPS, method, path)
                    self.assertEqual(0, len(policy.allow_methods))
                    self.assertGreater(len(policy.deny_methods), 0)

    def test_non_admin_group_cannot_read_other_admin_resources(self):
        for path in ['/admin/users', '/admin/groups', '/admin/credentialmanager',
                     '/admin/schemas', '/admin/roleX', '/admin/role/1', '/admin/policy/1',
                     '/admin/schema/', '/admin/schema/server/extra']:
            with self.subTest(path=path):
                policy = self._evaluate(NON_ADMIN_GROUPS, 'GET', path)
                self.assertEqual(0, len(policy.allow_methods))
                self.assertGreater(len(policy.deny_methods), 0)

    def test_user_without_any_group_cannot_read(self):
        policy = self._evaluate(None, 'GET', '/admin/schema')
        self.assertEqual(0, len(policy.allow_methods))
        self.assertGreater(len(policy.deny_methods), 0)

    def test_admin_group_unchanged(self):
        for method in ['GET', 'PUT']:
            with self.subTest(method=method):
                policy = self._evaluate(['admin'], method, '/admin/users')
                self.assertEqual(1, len(policy.allow_methods))
                self.assertEqual(0, len(policy.deny_methods))


@mock.patch.dict('os.environ', {**test_common_utils.default_mock_os_environ})
class BackendReadOnlyAdminApiTest(TestCase):

    @staticmethod
    def _event(method, resource, groups):
        return {
            'httpMethod': method,
            'resource': resource,
            'requestContext': {
                'requestId': 'req-1',
                'authorizer': {'cognito:groups': groups},
            },
        }

    @staticmethod
    def _cognito_event(method, resource, groups):
        return {
            'httpMethod': method,
            'resource': resource,
            'requestContext': {
                'requestId': 'req-1',
                'authorizer': {'claims': {'cognito:groups': groups}},
            },
        }

    def test_non_admin_group_can_read_console_resources(self):
        import cmf_utils
        for resource in ['/admin/schema', '/admin/schema/{schema_name}', '/admin/role', '/admin/policy']:
            with self.subTest(resource=resource):
                self.assertTrue(cmf_utils.is_admin_request(
                    self._event('GET', resource, 'operator')))
        # /login/groups uses the COGNITO_USER_POOLS authorizer, so groups arrive in claims.
        self.assertTrue(cmf_utils.is_admin_request(
            self._cognito_event('GET', '/login/groups', '[readonly]')))

    def test_non_admin_group_cannot_write_console_resources(self):
        import cmf_utils
        for method in ['PUT', 'POST', 'DELETE']:
            for resource in ['/admin/schema/{schema_name}', '/admin/role', '/admin/policy']:
                with self.subTest(method=method, resource=resource):
                    self.assertFalse(cmf_utils.is_admin_request(
                        self._event(method, resource, 'readonly')))

    def test_non_admin_group_cannot_read_other_admin_resources(self):
        import cmf_utils
        for resource in ['/admin/users', '/admin/groups', '/admin/role/{role_id}', None]:
            with self.subTest(resource=resource):
                self.assertFalse(cmf_utils.is_admin_request(
                    self._event('GET', resource, 'readonly')))

    def test_read_without_any_group_is_denied(self):
        import cmf_utils
        self.assertFalse(cmf_utils.is_admin_request(self._event('GET', '/admin/schema', '')))

    def test_read_without_authorizer_context_fails_closed(self):
        import cmf_utils
        event = {'httpMethod': 'GET', 'resource': '/admin/schema',
                 'requestContext': {'requestId': 'req-1'}}
        self.assertFalse(cmf_utils.is_admin_request(event))
