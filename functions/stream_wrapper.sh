#!/bin/sh
# Start the streaming runtime loop in place of the managed bootstrap.
cd "${LAMBDA_TASK_ROOT:-/var/task}" || exit 1
exec python3 -m functions.stream_runtime
