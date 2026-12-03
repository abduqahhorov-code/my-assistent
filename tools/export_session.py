"""Export the local Telethon SQLite session as a StringSession.

Run this only on the trusted computer where assistant_session.session exists.
Never commit or share the printed value.
"""

from pathlib import Path

from telethon.sessions import SQLiteSession, StringSession


session_name = Path(__file__).resolve().parent.parent / "assistant_session"
session = SQLiteSession(str(session_name))

if not session.auth_key:
    raise SystemExit("Telegram session topilmadi yoki hali login qilinmagan.")

string_session = StringSession()
string_session.set_dc(session.dc_id, session.server_address, session.port)
string_session.auth_key = session.auth_key
print(string_session.save())
