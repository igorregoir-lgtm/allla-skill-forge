import assert from "node:assert/strict";
import { test } from "node:test";
import agent from "../bot/agent.js";
import { DEFAULT_MODEL_ID, modelChoice } from "../bot/lib/model.js";

test("the default model keeps its default parameters", () => {
  assert.deepEqual(modelChoice({}), {
    id: DEFAULT_MODEL_ID,
    params: [
      { id: "reasoning_effort", value: "high" },
      { id: "fast", value: "true" },
    ],
  });
  assert.equal(modelChoice({ SKILLFORGE_MODEL: "   " }).id, DEFAULT_MODEL_ID);
});

test("another model gets only the parameters given", () => {
  assert.deepEqual(modelChoice({ SKILLFORGE_MODEL: "gpt-5.2" }), { id: "gpt-5.2", params: [] });
  assert.deepEqual(modelChoice({ SKILLFORGE_MODEL: "gpt-5.2", SKILLFORGE_MODEL_PARAMS: "reasoning_effort=medium, verbosity=low" }), {
    id: "gpt-5.2",
    params: [
      { id: "reasoning_effort", value: "medium" },
      { id: "verbosity", value: "low" },
    ],
  });
});

test("a malformed parameter list is refused, not guessed", () => {
  for (const bad of ["fast", "fast=", "=true", "a=b=c", "fast=true,"]) {
    assert.throws(() => modelChoice({ SKILLFORGE_MODEL_PARAMS: bad }), /SKILLFORGE_MODEL_PARAMS/, bad);
  }
});

test("the agent takes its model from the configuration", () => {
  assert.deepEqual((agent as unknown as { model: unknown }).model, modelChoice());
});
