import discord
from discord.ext import tasks, commands
import aiosqlite
import asyncio
import botlog as bl
import timeywimey

from config import IDGI, DENIED


class Part(commands.Cog, name="Part"):
    def __init__(self, bot: commands.Bot, db: aiosqlite.Connection):
        self.bot = bot
        self.db = db
        self.part_loop.start()

    @commands.command(aliases=["snooze"])
    @commands.guild_only()
    @commands.bot_has_permissions(manage_roles=True)
    async def part(self, ctx: commands.Context, *, post: str = ""):
        """!part 2 hours/days/etc. Leaves channel for specified time."""
        bl.log(self.part, ctx)
        member = ctx.author
        _, due, parse_status = timeywimey.parse_time(post)
        if parse_status == 0:
            await ctx.message.add_reaction(IDGI)
            return

        try:
            parted = await self.leave(member, ctx.channel, due)
        except AttributeError:
            await ctx.reply(
                "You are probably trying to use this command in a thread. Threads inherit their permissions from their parent channel, so this doesn't work. You can try leaving the thread instead."
            )
            return
        if not parted:
            await ctx.message.add_reaction(DENIED)

    async def leave(self, member: discord.Member, channel, due: int) -> bool:
        """Hide the channel from the member until `due`.

        Returns False without doing anything if somebody else (eg. a moderator) already hid
        the channel from them, since the timer would otherwise undo that later."""
        overwrite = channel.overwrites_for(member)
        if overwrite.read_messages is False:
            pending = await self.db.execute(
                """
                SELECT 1 FROM part
                WHERE UserID = (?)
                AND ChannelID = (?)
                AND Error IS NULL;
                """,
                (member.id, channel.id),
            )
            if await pending.fetchone() is None:
                return False

        # Only touch read_messages, the member's other permissions in this channel stay.
        overwrite.read_messages = False
        await channel.set_permissions(member, overwrite=overwrite)

        await self.db.execute(
            """
            INSERT INTO part(UserID, GuildID, ChannelID, Due, Error)
            VALUES (?, ?, ?, ?, ?);
            """,
            (member.id, channel.guild.id, channel.id, due, None),
        )
        await self.db.commit()
        return True

    @commands.command()
    async def rejoin(self, ctx: commands.Context, *, post: str = ""):
        """Rejoins all !part-ed channels."""
        bl.log(self.rejoin, ctx)

        tasks = await self.db.execute(
            """
            SELECT rowid, UserID, GuildID, ChannelID FROM part
            WHERE UserID = (?)
            AND Error IS NULL;
            """,
            (ctx.author.id,),
        )

        async with asyncio.TaskGroup() as tg:
            for row in await tasks.fetchall():
                tg.create_task(self.unpart(row))

    async def unpart(self, row: aiosqlite.Row):
        try:
            guild: discord.Guild = self.bot.get_guild(row["GuildID"])
            channel: discord.Channel = guild.get_channel(row["ChannelID"])
            member: discord.Member = guild.get_member(row["UserID"])
            if channel is None or member is None:
                raise LookupError("Channel or member no longer exists.")

            # Give back read access, and keep whatever else is set for this member.
            overwrite = channel.overwrites_for(member)
            overwrite.read_messages = None
            await channel.set_permissions(
                member, overwrite=None if overwrite.is_empty() else overwrite
            )
        except (AttributeError, LookupError, discord.DiscordException) as e:
            # Has to be caught: an exception escaping from here stops part_loop for good.
            bl.error_log.exception(e)
            await self.db.execute(
                """
                UPDATE part
                SET Error = (?)
                WHERE rowid = (?);
                """,
                [repr(e), row["rowid"]],
            )
        else:
            await self.db.execute(
                """
                DELETE FROM part
                WHERE rowid = (?);
                """,
                [row["rowid"]],
            )
        await self.db.commit()

    @tasks.loop(seconds=1)
    async def part_loop(self):
        now = timeywimey.right_now() + 1
        tasks = await self.db.execute(
            """
            SELECT rowid, *
            FROM part
            WHERE Due <= (?)
            AND Error IS NULL;
            """,
            [now],
        )

        async with asyncio.TaskGroup() as tg:
            for row in await tasks.fetchall():
                tg.create_task(self.unpart(row))

    @part_loop.before_loop
    async def before_loop(self):
        await self.bot.wait_until_ready()

    async def cog_unload(self):
        self.part_loop.stop()
