import random
import re
import time

import aiosqlite
import httpx
import discord
from discord.ext import commands

import botlog as bl
import counter
import fixtwitter
import ownertools
import part
import reminders
import timeywimey
import yud
import tbdtools
import titles
import db
from config import (
    BLUE_PORTAL,
    DENIED,
    IDGI,
    KEY,
    DB_LOCATION,
    BACKUPS_LOCATION,
    LOAD_COUNTER,
    LOAD_FIXTWITTER,
    LOAD_OWNERTOOLS,
    LOAD_PART,
    LOAD_REMINDERS,
    LOAD_YUD,
    LOAD_TBDTOOLS,
    LOAD_TITLES,
    ORANGE_PORTAL,
)


class CustomBot(commands.Bot):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.db_connection = None

    async def close(self):
        await super().close()
        # The aiosqlite worker thread keeps the process alive until it is closed.
        if self.db_connection is not None:
            await self.db_connection.close()
            self.db_connection = None


MAX_HOTWORDS_PER_USER = 25
MIN_HOTWORD_LENGTH = 3
MAX_HOTWORD_LENGTH = 50

# Intents
intents = discord.Intents.all()
intents.presences = False  # Not used anywhere
# Status
activity = discord.Activity(
    type=discord.ActivityType.listening, name="Poasting! Type '!help' for commands."
)
TBotD = CustomBot(
    command_prefix="!",
    activity=activity,
    intents=intents,
    status=discord.Status.online,
    # Several commands echo user input. Never let that ping @everyone or a role.
    allowed_mentions=discord.AllowedMentions(everyone=False, roles=False),
)


@TBotD.event
async def on_ready():
    print("Ready!")
    print(time.strftime("%b %d %Y %H:%M:%S", time.localtime()))

    # on_ready fires again after some reconnects. Everything below is one-time setup.
    if TBotD.db_connection is not None:
        return

    try:
        db.initialise_database(DB_LOCATION)
        db.backup(DB_LOCATION, BACKUPS_LOCATION)
        connection: aiosqlite.Connection = await db.get_database(DB_LOCATION)
        TBotD.db_connection = connection
    except FileNotFoundError as e:
        bl.error_log.exception(e)
        print(f"{e}")
        print(
            "Database file not found. Initialise via `db.py` or move to right folder."
        )
        await TBotD.close()
    except Exception as e:
        bl.error_log.exception(e)
        print(f"{e}")
        await TBotD.close()

    app = await TBotD.application_info()
    TBotD.owner_id = app.owner.id

    # Cogs:
    # Owner tools, to kill the bot and to puppet it
    if LOAD_OWNERTOOLS:
        await TBotD.add_cog(
            ownertools.OwnerTools(TBotD, connection, timeywimey.right_now())
        )

    # !remindme
    if LOAD_REMINDERS:
        await TBotD.add_cog(reminders.Reminders(TBotD, connection))
    # Counts the number of reacted emojis, guild names, tbd-strings
    if LOAD_COUNTER:
        await TBotD.add_cog(counter.Counter(TBotD, connection))
    # !part command
    if LOAD_PART:
        await TBotD.add_cog(part.Part(TBotD, connection))
    # "Fixes" Twitter links. Relies on vxtwitter.
    if LOAD_FIXTWITTER:
        await TBotD.add_cog(fixtwitter.FixTwitter(TBotD))
    # Posts Yud
    if LOAD_YUD:
        await TBotD.add_cog(yud.Yud(TBotD, connection))
    # !tbd, !onthisday, !names: looks back at the names the server had
    if LOAD_TITLES:
        await TBotD.add_cog(titles.Titles(TBotD, connection))

    # Tools for a single specific guild (ie. tbd)
    if LOAD_TBDTOOLS:
        await TBotD.add_cog(tbdtools.TBDTools(TBotD, connection))


async def grok(message):
    answer = ""
    rng = random.randint(0, 99)
    if 0 <= rng < 30:
        answer = "yeah"
    elif 30 <= rng < 60:
        answer = "nah"
    elif 60 <= rng < 80:
        answer = await fetch_random_verse()
    else:
        answer = random.choice(
            [
                "meditate upon it and become wiser",
                "hmmmmm yeah nah, mhmmm maybe, idk",
                "😏",
                "As a large language model I can't help you with this request.",
            ]
        )
    await message.reply(answer)


@TBotD.event
async def on_message(message):
    await TBotD.process_commands(message)
    if message.author.bot:
        return
    if (
        "grok is this true" in message.content.lower()
        or "gork is this true" in message.content.lower()
    ):
        await grok(message)
    if message.guild is None:
        return
    connection = TBotD.db_connection
    if connection is None:
        return
    cursor = await connection.execute("SELECT UserID, Hotword FROM hotwords")
    rows = await cursor.fetchall()
    user_hotwords = {}
    for row in rows:
        user_id = row["UserID"]
        hotword = row["Hotword"]
        if user_id not in user_hotwords:
            user_hotwords[user_id] = []
        user_hotwords[user_id].append(hotword)
    for user_id, hotwords in user_hotwords.items():
        user = TBotD.get_user(user_id)
        if not user:
            continue
        if user not in message.channel.members:
            continue
        found = []
        for hotword in hotwords:
            pattern = r"\b" + re.escape(hotword) + r"\b"
            flags = re.IGNORECASE
            if re.search(pattern, message.content, flags=flags) is not None:
                found.append(hotword)
        if not found:
            continue
        # Trimmed, since Discord rejects messages longer than 2000 characters.
        answer = f"Hotword detected in message: {message.content[:1500]}\nLink: {message.jump_url}"
        try:
            await user.send(answer)
        except discord.DiscordException as e:
            # eg. this user has DMs closed. The others still want their notifications.
            bl.error_log.warning(f"Unable to send hotword DM to {user_id}: {e!r}")


@TBotD.command()
async def addhotword(ctx, *, hotword: str):
    """Add a hotword to be notified about."""
    bl.log(addhotword, ctx)
    if not MIN_HOTWORD_LENGTH <= len(hotword) <= MAX_HOTWORD_LENGTH:
        await ctx.send(
            f"A hotword needs to be between {MIN_HOTWORD_LENGTH} and {MAX_HOTWORD_LENGTH} characters long."
        )
        return
    hotwords = await db.get_hotwords(TBotD.db_connection, ctx.author.id)
    if MAX_HOTWORDS_PER_USER <= len(hotwords):
        await ctx.send(f"You can't have more than {MAX_HOTWORDS_PER_USER} hotwords.")
        return
    await db.add_hotword(TBotD.db_connection, ctx.author.id, hotword)
    await ctx.send(f"Added hotword: {hotword}")


@TBotD.command()
async def removehotword(ctx, *, hotword: str):
    """Remove a hotword."""
    bl.log(removehotword, ctx)
    await db.remove_hotword(TBotD.db_connection, ctx.author.id, hotword)
    await ctx.send(f"Removed hotword: {hotword}")


@TBotD.command()
async def listhotwords(ctx):
    """List all your hotwords."""
    bl.log(listhotwords, ctx)
    hotwords = await db.get_hotwords(TBotD.db_connection, ctx.author.id)
    if hotwords:
        await ctx.send(f"Your hotwords: {', '.join(hotwords)}")
    else:
        await ctx.send("You have no hotwords.")


@TBotD.command()
async def roll(ctx, *, dice: str = "1d2"):
    """Example: !roll 2d6"""
    bl.log(roll, ctx)
    p = re.compile(r"\dd\d{1,7}", re.IGNORECASE)
    temp = p.match(dice)
    if temp is None:
        await ctx.message.add_reaction(IDGI)
        return
    dice = temp.group()
    k, n = map(int, dice.split("d"))
    if n < 1:
        await ctx.message.add_reaction(IDGI)
        return
    rolls = [random.randint(1, n) for i in range(k)]
    output = f"{ctx.author.name} rolls {k}d{n}: " + ", ".join(map(str, rolls))
    if k > 1:
        output += f" for a total of {sum(rolls)}."
    await ctx.channel.send(output)


@TBotD.command(aliases=["pick"])
async def choose(ctx, *, post: str = ""):
    """Example: !choose Big Yud, small yud, wide yud"""
    bl.log(choose, ctx)
    choices = post.split(",")
    if len(choices) <= 1:
        await ctx.message.add_reaction(IDGI)
    else:
        await ctx.channel.send(f"{random.choice(choices)}!", reference=ctx.message)


@TBotD.command()
async def now(ctx):
    """What time is it?"""
    bl.log(now, ctx)
    cnow = timeywimey.right_now()
    await ctx.channel.send(
        f"It is {timeywimey.epoch2iso(cnow)} in bot time! "
        f"It is <t:{cnow}> in your timezone! Unix time: {cnow}"
    )


@TBotD.command()
async def ping(ctx, *, _: str = ""):
    """Pong!"""
    bl.log(ping, ctx)
    await ctx.channel.send("Pong!")


@TBotD.command(aliases=["teleport"])
async def portal(ctx: commands.Context, *, arg: str = ""):
    """Create a portal to facilitate inter-channel travel. eg. !portal #silly funny doge."""
    bl.log(portal, ctx)

    if ctx.guild is None:
        await ctx.message.add_reaction(IDGI)
        return

    if not ctx.message.raw_channel_mentions:
        await ctx.message.add_reaction(IDGI)
        return

    channel = ctx.guild.get_channel_or_thread(ctx.message.raw_channel_mentions[0])
    if not isinstance(channel, discord.TextChannel):
        await ctx.message.add_reaction(IDGI)
        return

    # The portal is posted by the bot, so check that the user could have posted there.
    permissions = channel.permissions_for(ctx.author)
    if not (permissions.read_messages and permissions.send_messages):
        await ctx.message.add_reaction(DENIED)
        return

    what = arg.split(maxsplit=1)
    if len(what) == 2:
        what = what[1]
    else:
        what = ""
    try:
        # Post target portal
        embed = discord.Embed(
            title=f"Portal from #{ctx.channel}",
            color=0xE01B24,
            url=ctx.message.jump_url,
            description=what,
        )
        embed.set_author(
            name=ctx.author.display_name, icon_url=ctx.author.display_avatar.url
        )
        embed.set_thumbnail(url=ORANGE_PORTAL)
        target_msg = await channel.send(content=ctx.message.jump_url, embed=embed)

        # Post origin portal
        embed = discord.Embed(
            title=f"Portal to #{channel}",
            color=0xE01B24,
            url=target_msg.jump_url,
            description=what,
        )
        embed.set_author(
            name=ctx.author.display_name, icon_url=ctx.author.display_avatar.url
        )
        embed.set_thumbnail(url=BLUE_PORTAL)
        await ctx.channel.send(content=target_msg.jump_url, embed=embed)

        # Edit target portal to correctly link to origin portal
        embed = discord.Embed(
            title=f"Portal from #{ctx.channel}",
            color=0xE01B24,
            url=ctx.message.jump_url,
            description=what,
        )
        embed.set_author(
            name=ctx.author.display_name, icon_url=ctx.author.display_avatar.url
        )
        embed.set_thumbnail(url=ORANGE_PORTAL)
        await target_msg.edit(content=ctx.message.jump_url, embed=embed)

    except discord.errors.Forbidden:
        await ctx.message.add_reaction(DENIED)
        bl.error_log.exception("Incapable of posting portal in that channel.")
    except discord.errors.HTTPException:
        await ctx.message.add_reaction(DENIED)
        bl.error_log.exception("HTTPException, should not happen.")


@TBotD.command(hidden=True)
async def bottle(ctx: commands.Context):
    """This is deprecated for the time being! Use !choose instead."""
    bl.log(bottle, ctx)
    await ctx.reply("The !bottle command is now called !choose. Use that instead.")


@TBotD.command()
async def bible(ctx: commands.Context):
    bl.log(bible, ctx)
    verse = await fetch_random_verse()
    await ctx.reply(verse)


@TBotD.command()
async def when(ctx: commands.Context, *, post: str = ""):
    """Parse a date!"""
    bl.log(when, ctx)
    now, then, parse_status = timeywimey.parse_time(post)
    if not parse_status:
        await ctx.reply("Sorry, I was unable to parse this message.")
        return
    content = f"I parse this as <t:{then}:F>, ie. <t:{then}:R>. This is ``{then}`` in Unix time. Relative timestamps: \n"
    formats = [":t", ":T", ":d", ":D", "", ":F", ":R"]
    content += "".join(
        [f"Type ``<t:{then}{flag}>`` to write <t:{then}{flag}>.\n" for flag in formats]
    )
    await ctx.reply(content=content)


@TBotD.event
async def on_command_error(ctx: commands.Context, error: commands.CommandError):
    # Handle common errors using match case
    match error:
        case commands.CommandNotFound():
            # Any message starting with '!' ends up here. Not worth logging.
            await ctx.message.add_reaction(DENIED)
        case commands.MissingRequiredArgument():
            await ctx.message.add_reaction(IDGI)
        case commands.BadArgument():
            await ctx.message.add_reaction(IDGI)
        case commands.CommandOnCooldown():
            await ctx.send(
                f"You're using this command too fast. Try again in {error.retry_after:.2f} seconds."
            )
        case commands.MissingPermissions():
            await ctx.message.add_reaction(DENIED)
        case commands.BotMissingPermissions():
            await ctx.message.add_reaction(DENIED)
        case commands.NotOwner():
            await ctx.message.add_reaction(DENIED)
        case commands.NoPrivateMessage():
            await ctx.reply(
                "Sorry, this command can only be used on a server, not in DMs."
            )
        case commands.CheckFailure():
            # eg. is_tbd_member() failed
            await ctx.message.add_reaction(DENIED)
        case _:
            # For all other exceptions, log the error
            bl.error_log.exception(
                f"on_command_error : {error} : {ctx.message.content}"
            )
            await ctx.message.add_reaction(DENIED)


async def fetch_random_verse() -> str:
    answer = "(1 Kings 2:23) And he went up from thence unto Bethel: and as he was going up by the way, there came forth little children out of the city, and mocked him, and said unto him, Go up, thou bald head; go up, thou bald head."
    async with httpx.AsyncClient() as client:
        try:
            response = await client.get("https://bible-api.com/data/web/random")
            response.raise_for_status()
            data = response.json().get("random_verse", {})
            book = data.get("book", "Unknown Book")
            chapter = data.get("chapter", 0)
            verse = data.get("verse", 0)
            text = data.get(
                "text",
                "The industrial revolution and its consequences have been a disaster for the human race.",
            ).strip()
            answer = f'({book} {chapter}:{verse}) "{text}"'
        except httpx.HTTPError as exc:
            bl.error_log.exception(exc)
    return answer


if __name__ == "__main__":
    print("Running bot now...")
    TBotD.run(KEY)
    print("Bot is terminating.")
