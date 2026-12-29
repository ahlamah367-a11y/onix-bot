# Keeping ONIX panels working

Use the same Discord application and run `python mega_bot_upgraded-1.py`.
Set DISCORD_TOKEN as a host secret. Install requirements.txt before starting.

## Storage

Keep the existing working directory on persistent storage or set ONIX_DATA_DIR
to a writable persistent directory. The variable alone cannot make temporary
storage durable. Do not start with an empty directory when migrating.

Stop the old bot before copying state. Copy all runtime JSON files, the SQLite
database (including any WAL and SHM files), and ticket_data/ if present.
Also migrate paths overridden with MEGA_DB_FILE or ONIX_TICKET_DIR.
Keep these files private and outside Git. Start only one instance.

## Checks

Run `python -m unittest discover`. In a test guild, publish a general panel,
a role panel and a ticket panel. Submit an application and leave it pending.
Restart with the same data. Verify the original messages respond, role buttons
still target their own roles, and the pending review accepts one decision.

Persistent public controls register before the Discord gateway connects.
Private menus, verification challenges and unfinished forms must be opened
again. Missing state cannot be recovered from message IDs alone.
