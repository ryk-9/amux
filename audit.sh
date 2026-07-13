#!/bin/bash

# Exit on any unexpected script errors (though psql errors will just print to stderr)
set -e

DB_NAME="agentix"

# Grab the latest session ID
SID=$(psql $DB_NAME -t -c "SELECT id FROM sessions ORDER BY created_at DESC LIMIT 1;" | tr -d ' \n')

if [ -z "$SID" ]; then
    echo "Error: No session ID found in the database."
    exit 1
fi

echo "========================================="
echo " Analyzing Session: $SID"
echo "========================================="

echo -e "\n=== 1. Session Status + Timing ==="
psql $DB_NAME -x -c "
SELECT id, left(task,80) AS task, status, 
       created_at, closed_at,
       ROUND(EXTRACT(EPOCH FROM (closed_at - created_at))::numeric, 1) AS duration_sec
FROM sessions WHERE id = '$SID';"

echo -e "\n=== 2. Agent Routing ==="
# Capture output to evaluate the conditional requirement
ROUTING_LOG=$(psql $DB_NAME -c "
SELECT DISTINCT agent_id, event_type, COUNT(*) as count
FROM audit_log WHERE session_id = '$SID'
GROUP BY agent_id, event_type
ORDER BY agent_id, event_type;")

echo "$ROUTING_LOG"

echo -e "\n=== 3. Blackboard Keys in Write Order ==="
psql $DB_NAME -x -c "
SELECT key, agent_id, version, created_at
FROM blackboard WHERE session_id = '$SID'
ORDER BY created_at;"

# --- Conditional Check ---
# If agent_id column doesn't show research, writing, and critic, exit early.
if ! echo "$ROUTING_LOG" | grep -q "research" || \
   ! echo "$ROUTING_LOG" | grep -q "writing" || \
   ! echo "$ROUTING_LOG" | grep -q "critic"; then
    echo -e "\n[!] ROUTING FAILED: 'research', 'writing', and/or 'critic' did not run."
    echo "Exiting early before running content queries."
    exit 1
fi

echo -e "\n[+] Routing check passed. Proceeding with content queries..."
echo "-----------------------------------------"

echo -e "\n=== 4. Research Results (Findings + Sources) ==="
psql $DB_NAME -x -c "
SELECT 
  value->>'outcome'  AS outcome,
  value->>'summary'  AS summary,
  value->'sources'   AS sources,
  jsonb_array_length(value->'findings') AS finding_count
FROM blackboard 
WHERE session_id = '$SID' AND key LIKE '%research%'
ORDER BY version DESC LIMIT 1;"

echo -e "\n=== 5. Writing Result ==="
psql $DB_NAME -x -c "
SELECT
  value->>'outcome'       AS outcome,
  value->>'artifact_path' AS artifact_path,
  value->>'summary'       AS summary,
  value->>'reason'        AS reason
FROM blackboard
WHERE session_id = '$SID' AND key LIKE '%writing%'
ORDER BY version DESC LIMIT 1;"

echo -e "\n=== 6. Critique Result ==="
psql $DB_NAME -x -c "
SELECT
  value->>'passed'    AS passed,
  value->>'score'     AS score,
  jsonb_pretty(value->'items') AS rubric_items
FROM blackboard
WHERE session_id = '$SID' AND key LIKE '%critique%'
ORDER BY version DESC LIMIT 1;"

echo -e "\n=== 7. Token Spend Per Agent ==="
psql $DB_NAME -c "
SELECT 
  agent_id,
  SUM((payload->>'input_tokens')::int)  AS input_tokens,
  SUM((payload->>'output_tokens')::int) AS output_tokens,
  COUNT(*) AS llm_calls
FROM audit_log
WHERE session_id = '$SID' AND event_type = 'llm_response'
GROUP BY agent_id
ORDER BY (SUM((payload->>'input_tokens')::int) + SUM((payload->>'output_tokens')::int)) DESC;"

echo -e "\n=== 8. Bridge Output (Promoted to Long-Term Memory) ==="
psql $DB_NAME -x -c "
SELECT task_type, outcome, summary
FROM session_summaries
WHERE session_id = '$SID';"

echo -e "\n--- Entities Updated Recently ---"
psql $DB_NAME -c "
SELECT name, type, attributes
FROM entities
WHERE last_updated > NOW() - INTERVAL '10 minutes'
ORDER BY last_updated DESC;"

echo -e "\n=== 9. Errors ==="
psql $DB_NAME -x -c "
SELECT agent_id, payload->>'error_type' AS type,
       payload->>'message' AS message,
       payload->'context' AS context
FROM audit_log
WHERE session_id = '$SID' AND event_type = 'error'
ORDER BY timestamp;"

echo -e "\n=== 10. Actual Output File ==="
if [ -f "reports/mcp_overview.md" ]; then
    cat reports/mcp_overview.md
else
    echo "[!] File 'reports/mcp_overview.md' not found."
fi

echo -e "\nDone."