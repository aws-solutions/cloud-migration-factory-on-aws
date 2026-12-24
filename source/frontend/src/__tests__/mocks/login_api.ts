/*
 * Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
 * SPDX-License-Identifier: Apache-2.0
 */

import { rest } from "msw";

export const mock_login_api = [
  rest.get("/login/groups", (request, response, context) => {
    return response(context.status(200), context.json([]));
  }),
  rest.get("/login/permissions", (request, response, context) => {
    return response(context.status(200), context.json({}));
  }),
];
