import asyncio
import tempfile
import unittest
from pathlib import Path

import pokemon_game


class PokemonGamePersistenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_db = pokemon_game.DB_PATH
        self.old_data = pokemon_game.DATA_DIR
        pokemon_game.DB_PATH = Path(self.temp.name) / "pokemon-test.sqlite3"
        pokemon_game.DATA_DIR = Path(self.temp.name)
        asyncio.run(pokemon_game.init_db())

    def tearDown(self):
        pokemon_game.DB_PATH = self.old_db
        pokemon_game.DATA_DIR = self.old_data
        self.temp.cleanup()

    def test_guild_config_is_separate_and_timer_persists(self):
        async def run():
            await pokemon_game.save_config(10, enabled=1, spawn_channel_id=111, spawn_interval=900)
            await pokemon_game.save_config(20, enabled=0, spawn_channel_id=222, spawn_interval=3600)
            first = await pokemon_game.get_config(10)
            second = await pokemon_game.get_config(20)
            self.assertEqual(first["spawn_channel_id"], 111)
            self.assertEqual(first["spawn_interval"], 900)
            self.assertEqual(second["spawn_channel_id"], 222)
            self.assertEqual(second["spawn_interval"], 3600)
        asyncio.run(run())

    def test_member_can_choose_starter_only_once_and_collection_persists(self):
        async def run():
            self.assertTrue(await pokemon_game.choose_starter(1, 100, "Bulbasaur", 1))
            self.assertFalse(await pokemon_game.choose_starter(1, 100, "Charmander", 4))
            profile = await pokemon_game.get_profile(1, 100)
            collection = await pokemon_game.get_collection(1, 100)
            self.assertEqual(profile["starter_name"], "Bulbasaur")
            self.assertEqual(len(collection), 1)
            self.assertEqual(collection[0]["pokemon_name"], "Bulbasaur")
            self.assertEqual(collection[0]["level"], 1)
        asyncio.run(run())

    def test_wild_pokemon_can_be_caught_once_by_one_trainer(self):
        async def run():
            await pokemon_game.choose_starter(1, 100, "Squirtle", 7)
            await pokemon_game.choose_starter(1, 200, "Charmander", 4)
            await pokemon_game.spawn_wild(1, "Pikachu", 25, "https://example.test/pika.gif", 900)
            caught = await pokemon_game.catch_wild(1, 100, "pikachu")
            second = await pokemon_game.catch_wild(1, 200, "Pikachu")
            self.assertEqual(caught["pokemon_name"], "Pikachu")
            self.assertIsNone(second)
            self.assertEqual(len(await pokemon_game.get_collection(1, 100)), 2)
        asyncio.run(run())

    def test_unstarted_member_cannot_catch_and_wrong_name_does_not_consume_spawn(self):
        async def run():
            await pokemon_game.spawn_wild(1, "Eevee", 133, "https://example.test/eevee.gif", 900)
            with self.assertRaises(PermissionError):
                await pokemon_game.catch_wild(1, 100, "Eevee")
            self.assertIsNone(await pokemon_game.catch_wild(1, 100, "Pikachu"))
            self.assertEqual((await pokemon_game.get_wild(1))["pokemon_name"], "Eevee")
        asyncio.run(run())

    def test_battle_xp_levels_pokemon_and_leaderboard_orders_trainer(self):
        async def run():
            await pokemon_game.choose_starter(1, 100, "Bulbasaur", 1)
            await pokemon_game.choose_starter(1, 200, "Squirtle", 7)
            own = (await pokemon_game.get_collection(1, 100))[0]
            result = None
            for _ in range(4):
                result = await pokemon_game.add_battle_xp(1, 100, own["id"], 25)
            self.assertTrue(result["leveled"])
            self.assertEqual(result["level"], 2)
            rows = await pokemon_game.leaderboard(1)
            self.assertEqual(rows[0]["user_id"], 100)
            self.assertEqual(rows[0]["highest_level"], 2)
        asyncio.run(run())

    def test_battle_cooldown_applies_to_both_trainers_and_expires(self):
        async def run():
            self.assertEqual(await pokemon_game.claim_battle_cooldown(1, [100, 200], 60), 0)
            remaining = await pokemon_game.claim_battle_cooldown(1, [200, 300], 60)
            self.assertGreater(remaining, 0)
            self.assertEqual(await pokemon_game.claim_battle_cooldown(2, [200, 300], 60), 0)
            async with __import__("aiosqlite").connect(pokemon_game.DB_PATH) as db:
                await db.execute(
                    "UPDATE pokemon_battle_cooldowns SET last_battle_at=? WHERE guild_id=1",
                    (0,),
                )
                await db.commit()
            self.assertEqual(await pokemon_game.claim_battle_cooldown(1, [100, 200], 60), 0)
        asyncio.run(run())

    def test_wild_spawn_embed_hides_species_name_and_prompts_for_catch_button(self):
        embed = pokemon_game.pokemon_embed(
            "Clefairy",
            "https://example.test/clefairy.gif",
            "💞 **Tap the 🎀 Catch button below, then type this Pokémon name!**\n*Quick, before it escapes! ⏳*",
            title="୨୧ A wild Pokémon appeared! 🌿",
            type_label="✨ Fairy",
            stage="Stage 2 • Evolution",
        )
        self.assertNotIn("Clefairy", embed.title)
        self.assertIn("🎀 Catch button below", embed.description)
        self.assertNotIn("Clefairy", embed.description)
        self.assertIn("**Type**  ✨ Fairy", embed.description)
        self.assertIn("**Evolution**  🌱 Stage 2 • Evolution", embed.description)
        self.assertNotIn("\\\\n", embed.description)

    def test_typed_pokemon_name_matches_case_insensitively_and_trims_spaces(self):
        wild = {"pokemon_name": "Pikachu", "expires_at": __import__("time").time() + 60}
        self.assertTrue(pokemon_game.pokemon_name_matches(wild, "  pIKaChu "))
        self.assertFalse(pokemon_game.pokemon_name_matches(wild, "Raichu"))
        self.assertFalse(pokemon_game.pokemon_name_matches(wild, ""))
        self.assertFalse(pokemon_game.pokemon_name_matches({**wild, "expires_at": 0}, "Pikachu"))

    def test_clear_wild_rolls_back_failed_spawn_post(self):
        async def run():
            await pokemon_game.spawn_wild(1, "Pikachu", 25, "https://example.test/pika.gif", 900)
            await pokemon_game.clear_wild(1, "Pikachu")
            self.assertIsNone(await pokemon_game.get_wild(1))
        asyncio.run(run())

    def test_pokemon_admin_panel_contains_test_center_button(self):
        view = pokemon_game.PokemonPanel(123)
        labels = [item.label for item in view.children if isinstance(item, __import__("discord").ui.Button)]
        self.assertIn("Pokémon Test Panel", labels)
        catch_view = pokemon_game.WildCatchView(123, "Pikachu")
        self.assertIsNone(catch_view.timeout)
        catch_button = next(item for item in catch_view.children if isinstance(item, __import__("discord").ui.Button))
        self.assertEqual(catch_button.custom_id, "pokemon_catch_active_spawn")
        self.assertEqual(catch_button.label, "Catch")
        self.assertEqual(str(catch_button.emoji), "🎀")
        catch_modal = pokemon_game.PokemonCatchModal(123, 25)
        self.assertEqual(catch_modal.pokemon_name.label, "Pokémon name")
        self.assertEqual(catch_modal.pokemon_name.max_length, 40)
        test_view = pokemon_game.PokemonTestPanel(123)
        test_labels = [item.label for item in test_view.children if isinstance(item, __import__("discord").ui.Button)]
        self.assertIn("Run Setup Checks", test_labels)
        self.assertIn("Send Test Preview", test_labels)

    def test_power_uses_level_and_species_id(self):
        self.assertGreater(
            pokemon_game.pokemon_power({"level": 5, "pokemon_id": 25}),
            pokemon_game.pokemon_power({"level": 1, "pokemon_id": 25}),
        )


if __name__ == "__main__":
    unittest.main()
