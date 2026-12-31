import asyncio
import tempfile
import unittest
import inspect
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

    def test_power_uses_level_and_species_id(self):
        self.assertGreater(
            pokemon_game.pokemon_power({"level": 5, "pokemon_id": 25}),
            pokemon_game.pokemon_power({"level": 1, "pokemon_id": 25}),
        )

    def test_all_nine_regions_have_three_correct_starters(self):
        expected = {
            "Kanto": (("Bulbasaur", 1), ("Charmander", 4), ("Squirtle", 7)),
            "Johto": (("Chikorita", 152), ("Cyndaquil", 155), ("Totodile", 158)),
            "Hoenn": (("Treecko", 252), ("Torchic", 255), ("Mudkip", 258)),
            "Sinnoh": (("Turtwig", 387), ("Chimchar", 390), ("Piplup", 393)),
            "Unova": (("Snivy", 495), ("Tepig", 498), ("Oshawott", 501)),
            "Kalos": (("Chespin", 650), ("Fennekin", 653), ("Froakie", 656)),
            "Alola": (("Rowlet", 722), ("Litten", 725), ("Popplio", 728)),
            "Galar": (("Grookey", 810), ("Scorbunny", 813), ("Sobble", 816)),
            "Paldea": (("Sprigatito", 906), ("Fuecoco", 909), ("Quaxly", 912)),
        }
        self.assertEqual(pokemon_game.REGION_STARTERS, expected)
        self.assertTrue(all(len(starters) == 3 for starters in pokemon_game.REGION_STARTERS.values()))

    def test_journey_starts_from_wild_catch_button_not_prefix_command(self):
        catch_view = inspect.getsource(pokemon_game.WildCatchView.catch_button)
        self.assertIn("JourneyStartView(self.guild_id, interaction.user.id)", catch_view)
        self.assertIn("Start Journey", inspect.getsource(pokemon_game.JourneyStartView))
        region_view = inspect.getsource(pokemon_game.RegionSelectView)
        self.assertIn("First Select • Choose your Pokémon Region", region_view)
        self.assertIn("StarterChoiceView", region_view)
        setup_source = inspect.getsource(pokemon_game.PokemonGame.setup)
        self.assertNotIn('name="cstart"', setup_source)
        self.assertNotIn("self.start_command(ctx)", setup_source)

    def test_catch_button_is_one_click_and_does_not_open_name_modal(self):
        source = inspect.getsource(pokemon_game.WildCatchView.catch_button)
        self.assertIn("catch_wild(self.guild_id, interaction.user.id, self.pokemon_name)", source)
        self.assertNotIn("send_modal", source)
        self.assertNotIn("WildCatchNameModal", inspect.getsource(pokemon_game))

    def test_new_log_and_leaderboard_channel_settings_persist(self):
        async def run():
            await pokemon_game.save_config(5, catch_log_channel_id=101, leaderboard_channel_id=102,
                weekly_leaderboard_channel_id=103, weekly_leaderboard_next_at=999)
            cfg = await pokemon_game.get_config(5)
            self.assertEqual(cfg["catch_log_channel_id"], 101)
            self.assertEqual(cfg["leaderboard_channel_id"], 102)
            self.assertEqual(cfg["weekly_leaderboard_channel_id"], 103)
            self.assertEqual(cfg["weekly_leaderboard_next_at"], 999)
        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
