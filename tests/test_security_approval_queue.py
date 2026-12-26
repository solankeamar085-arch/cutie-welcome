import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import aiosqlite

import security_moderation_approvals as approvals


class SecurityApprovalQueueTests(unittest.TestCase):
    def test_pending_requests_can_restore_all_and_failed_publish_is_closed(self):
        async def run():
            with tempfile.TemporaryDirectory() as temp_dir:
                db_path = str(Path(temp_dir) / "security.db")
                with patch.object(approvals, "DB_PATH", db_path):
                    await approvals.init_approval_db()
                    ids = []
                    for index in range(30):
                        ids.append(await approvals.create_approval(
                            9001, 1000 + index, 2000, "kick", f"Reason {index}"
                        ))

                    # Default restoration is unbounded; old pending buttons aren't lost at 25.
                    restored = await approvals.pending_approvals(9001)
                    self.assertEqual(len(restored), 30)
                    self.assertEqual(
                        {row["approval_id"] for row in restored},
                        set(ids),
                    )

                    failed_id = ids[-1]
                    await approvals.mark_failed_to_publish(9001, failed_id)
                    row = await approvals.get_approval(9001, failed_id)
                    self.assertEqual(row["status"], "failed_to_publish")
                    self.assertNotIn(
                        failed_id,
                        {item["approval_id"] for item in await approvals.pending_approvals(9001)},
                    )

                    # A different guild must never see this server's requests.
                    self.assertEqual(await approvals.pending_approvals(9002), [])

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
