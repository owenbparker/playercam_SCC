import unittest

from playercam import rlname

EPIC_CMD = ('"C:\\Program Files\\Epic Games\\rocketleague\\Binaries\\Win64\\RocketLeague.exe" -AUTH_LOGIN=unused '
            '-AUTH_PASSWORD=0123secret -AUTH_TYPE=exchangecode -epicapp=Sugar -epicenv=Prod -EpicPortal '
            '-epicusername="SCC Saint #1" -epicuserid=0123456789abcdef0123456789ABCDEF -epiclocale=en')

LOGINUSERS = '''"users"
{
\t"76561198000000001"
\t{
\t\t"AccountName"\t\t"login_one"
\t\t"PersonaName"\t\t"Old Account"
\t\t"MostRecent"\t\t"0"
\t}
\t"76561198000000002"
\t{
\t\t"AccountName"\t\t"login_two"
\t\t"PersonaName"\t\t"Saint \\"Turbo\\" Driver"
\t\t"MostRecent"\t\t"1"
\t}
}
'''


class RocketLeagueNameTests(unittest.TestCase):
    def test_epic_name_and_id_from_the_command_line(self):
        self.assertEqual(rlname.epic_from_args(EPIC_CMD),
                         {"platform": "Epic", "name": "SCC Saint #1", "account": "Epic|0123456789abcdef0123456789abcdef|0"})

    def test_epic_argument_quoted_whole_and_unquoted(self):
        self.assertEqual(rlname.epic_from_args('x.exe "-epicusername=Two Words" -epicuserid=abcdefabcdefabcd')["name"], "Two Words")
        self.assertEqual(rlname.epic_from_args("x.exe -epicusername=Solo -epiclocale=en")["name"], "Solo")

    def test_nothing_from_a_steam_or_empty_command_line(self):
        self.assertIsNone(rlname.epic_from_args('"C:\\steamapps\\common\\rocketleague\\RocketLeague.exe" -nomovie'))
        self.assertIsNone(rlname.epic_from_args(""))

    def test_the_sign_in_code_is_never_returned(self):
        self.assertNotIn("secret", repr(rlname.epic_from_args(EPIC_CMD)))

    def test_steam_signed_in_account(self):
        self.assertEqual(rlname.steam_from_loginusers(LOGINUSERS, 39734273)["name"], "Old Account")    # (32-bit account id)
        self.assertEqual(rlname.steam_from_loginusers(LOGINUSERS, 76561198000000001)["account"], "Steam|76561198000000001|0")

    def test_steam_most_recent_when_no_one_is_signed_in(self):
        self.assertEqual(rlname.steam_from_loginusers(LOGINUSERS),
                         {"platform": "Steam", "name": 'Saint "Turbo" Driver', "account": "Steam|76561198000000002|0"})

    def test_steam_account_missing_from_the_file_keeps_its_id(self):
        self.assertEqual(rlname.steam_from_loginusers(LOGINUSERS, 9)["account"], "Steam|76561197960265737|0")

    def test_looking_never_fails(self):
        # (On the Windows build machine this walks the real process list and
        # registry: Rocket League isn't running there.)
        got = rlname.rl_account()
        self.assertIn("found", got)
        if not got["found"]:
            self.assertTrue(got["why"])


if __name__ == "__main__":
    unittest.main()
