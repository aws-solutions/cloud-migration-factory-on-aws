#  Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
#  SPDX-License-Identifier: Apache-2.0

"""
GET /login/permissions

Returns the calling user's own effective entity access, so the console can
work out what the user may do without reading every role and policy through
the admin-only Admin API.
"""

import simplejson as json

from cmf_logger import logger, log_event_received
from cmf_utils import default_http_headers
from policy import MFAuth


def _response(status_code, body):
    return {
        'headers': {**default_http_headers},
        'statusCode': status_code,
        'body': json.dumps(body)
    }


def lambda_handler(event, _):
    log_event_received(event)

    # The route uses the Cognito user pool authorizer, so the caller's
    # validated token claims are in the request context. Fail closed if they
    # are missing: that means the route was wired without the authorizer.
    claims = ((event.get('requestContext') or {}).get('authorizer') or {}).get('claims')
    if not claims:
        logger.error('Access denied: request has no authorizer claims')
        return _response(403, {'errors': ['User is not authorized to perform this action.']})

    group_identity = claims.get('cognito:groups')  # //NOSONAR cognito:groups is the claim name
    try:
        entity_access = MFAuth().get_entity_access_for_groups(group_identity)
    except Exception as e:  # NOSONAR return a generic error, log the detail
        logger.error('Could not resolve user permissions: %s', e)
        return _response(500, {'errors': ['Could not load user permissions.']})

    return _response(200, entity_access)
