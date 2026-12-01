#!/usr/bin/env node
import { App } from "aws-cdk-lib";
import { AgentStack } from "../lib/agent-stack";

const app = new App();
new AgentStack(app, "AgentDash", {
  env: { account: process.env.CDK_DEFAULT_ACCOUNT, region: "us-east-1" },
});
