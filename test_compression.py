# test_compression.py
import asyncio
import json
from agentix.memory.compress import maybe_compress, CONTEXT_LIMIT, COMPRESSION_THRESHOLD


# build an artificially long messages array
def make_messages(n_tool_cycles: int) -> list:
    msgs = [{"role": "user", "content": "Analyze all Python files in this project."}]
    for i in range(n_tool_cycles):
        msgs.append(
            {
                "role": "assistant",
                "content": [
                    {
                        "type": "text",
                        "text": f"Step {i}: I will run bash to list files.",
                    },
                    {
                        "type": "tool_use",
                        "id": f"tu_{i}",
                        "name": "bash",
                        "input": {"command": f"ls -la /step{i}"},
                    },
                ],
            }
        )
        msgs.append(
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": f"tu_{i}",
                        "content": f"file_{i}_a.py  file_{i}_b.py  file_{i}_c.py",
                    }
                ],
            }
        )
    return msgs


class MockLogger:
    async def log(self, event_type, payload):
        print(f"[log] {event_type}")


async def test():
    logger = MockLogger()
    system = "You are a worker agent."

    messages = make_messages(20)
    print(f"messages before: {len(messages)}")

    # simulate being at 80% capacity — above threshold
    fake_token_count = int(CONTEXT_LIMIT * 0.80)

    compressed, was_compressed = await maybe_compress(
        messages=messages,
        token_count=fake_token_count,
        system_prompt=system,
        session_id="test-session",
        agent_id="worker",
        logger=logger,
    )

    assert was_compressed, "Expected compression to run at 80% capacity"
    assert len(compressed) < len(messages), (
        f"Expected fewer messages after compression: "
        f"{len(compressed)} vs {len(messages)}"
    )

    # first message must be preserved unchanged
    assert compressed[0]["content"] == "Analyze all Python files in this project."

    # second message must be the compression block
    assert "[COMPRESSED PRIOR CONTEXT]" in compressed[1]["content"]

    # tail must end with a tool_result (preserved from original)
    last_msg = compressed[-1]
    content = last_msg.get("content", [])
    assert isinstance(content, list)
    assert any(
        isinstance(b, dict) and b.get("type") == "tool_result" for b in content
    ), "Expected last message to be a tool_result"

    print(f"messages after:  {len(compressed)}")
    print(f"summary: {compressed[1]['content'][:2000]}...")
    print("\ncompression: ok")


asyncio.run(test())
