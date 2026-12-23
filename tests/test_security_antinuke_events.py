undefined

    def test_audit_timestamp_boundary_is_inclusive_but_outside_window_rejected(self):
        import asyncio
        from datetime import datetime, timezone
        from unittest.mock import MagicMock

        async def scenario(timestamp):
            guild = MagicMock()
            entry = MagicMock()
            entry.created_at = datetime.fromtimestamp(timestamp, tz=timezone.utc)
            entry.target.id = 123
            entry.user = MagicMock(id=456)

            async def audit_logs(**kwargs):
                yield entry

            guild.audit_logs = audit_logs
            return await security_antinuke_events._recent_audit_actor(
                guild, discord.AuditLogAction.channel_delete, 123, 100.0
            )

        # The documented correlation tolerance is [-8s, +5s], inclusive.
        for timestamp in (92.0, 105.0):
            with self.subTest(timestamp=timestamp):
                actor, entry = asyncio.run(scenario(timestamp))
                self.assertIsNotNone(actor)
                self.assertIsNotNone(entry)
        for timestamp in (91.999, 105.001):
            with self.subTest(timestamp=timestamp):
                actor, entry = asyncio.run(scenario(timestamp))
                self.assertIsNone(actor)
                self.assertIsNone(entry)

    def test_audit_entry_without_user_is_ignored(self):
        import asyncio
        from datetime import datetime, timezone
        from unittest.mock import MagicMock

        guild = MagicMock()
        entry = MagicMock()
        entry.created_at = datetime.fromtimestamp(100.0, tz=timezone.utc)
        entry.target.id = 123
        entry.user = None

        async def audit_logs(**kwargs):
            yield entry

        guild.audit_logs = audit_logs
        actor, matched = asyncio.run(security_antinuke_events._recent_audit_actor(
            guild, discord.AuditLogAction.channel_delete, 123, 100.0
        ))
        self.assertIsNone(actor)
        self.assertIsNone(matched)

    def test_audit_log_permission_or_http_failure_fails_closed(self):
        import asyncio
        from unittest.mock import MagicMock

        for error in (discord.Forbidden(MagicMock(), "no audit permission"),
                      discord.HTTPException(MagicMock(), "audit API unavailable")):
            with self.subTest(error=type(error).__name__):
                guild = MagicMock()

                async def audit_logs(**kwargs):
                    raise error
                    yield  # make this an async generator

                guild.audit_logs = audit_logs
                actor, matched = asyncio.run(
                    security_antinuke_events._recent_audit_actor(
                        guild, discord.AuditLogAction.channel_delete, 123, 100.0
                    )
                )
                self.assertIsNone(actor)
                self.assertIsNone(matched)
