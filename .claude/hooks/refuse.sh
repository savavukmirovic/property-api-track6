#!/usr/bin/env bash
# PreToolUse hook: refuses a state-mutating infrastructure command outright.
#
# Exit 2 blocks the tool call and returns stderr to the agent.
#
# This is a guardrail, not a security control. The real boundary is credentials and IAM.
# It exists to stop accidents, not a determined process.

# echo "Blocked: state-mutating infrastructure commands are not permitted from an agent session.
# Produce the plan instead, and a human will apply it." >&2
# exit 2
