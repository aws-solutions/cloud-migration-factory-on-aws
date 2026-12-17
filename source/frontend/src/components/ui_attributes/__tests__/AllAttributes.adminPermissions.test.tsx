/*
 * Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
 * SPDX-License-Identifier: Apache-2.0
 */

import React from "react";
import { render, screen } from "@testing-library/react";
import { server } from "../../../setupTests";
import AllAttributes from "../AllAttributes";
import { ToolsContextProvider } from "../../../contexts/ToolsContext";
import { EntitySchema } from "../../../models/EntitySchema";

const ADMIN_PATHS = ["/admin/role", "/admin/policy", "/admin/users", "/login/groups"];

function recordRequestedPaths() {
  const paths: string[] = [];
  server.events.on("request:start", (request) => {
    paths.push(request.url.pathname);
  });
  return paths;
}

function renderWithSchema(schema: EntitySchema) {
  return render(
    <ToolsContextProvider>
      <AllAttributes
        schema={schema}
        schemaName="wave"
        schemas={{ wave: schema }}
        item={{}}
        userAccess={{}}
        handleUserInput={jest.fn()}
        handleUpdateValidationErrors={jest.fn()}
        hideAudit={true}
      />
    </ToolsContextProvider>
  );
}

const nameAttribute = { name: "wave_name", description: "Wave Name", type: "string" };

afterEach(() => {
  server.events.removeAllListeners();
});

test("a form without policy or user relationships makes no admin API calls", async () => {
  const paths = recordRequestedPaths();
  renderWithSchema({ schema_name: "wave", attributes: [nameAttribute] } as unknown as EntitySchema);

  expect(await screen.findByText("Wave Name")).toBeInTheDocument();
  await new Promise((resolve) => setTimeout(resolve, 200));
  expect(paths.filter((path) => ADMIN_PATHS.includes(path))).toEqual([]);
});

test("a form with a policy relationship still loads the admin data it needs", async () => {
  const paths = recordRequestedPaths();
  renderWithSchema({
    schema_name: "wave",
    attributes: [
      nameAttribute,
      {
        name: "policy_id",
        description: "Policy",
        type: "relationship",
        rel_entity: "policy",
        rel_key: "policy_id",
        rel_display_attribute: "policy_name",
      },
    ],
  } as unknown as EntitySchema);

  expect(await screen.findByText("Wave Name")).toBeInTheDocument();
  await new Promise((resolve) => setTimeout(resolve, 200));
  expect(paths).toContain("/admin/policy");
});
