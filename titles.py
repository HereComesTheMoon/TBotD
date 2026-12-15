import datetime as dt
import random
from collections import Counter

import aiosqlite
import discord
from discord.ext import commands
from discord.utils import escape_markdown

import botlog as bl
import timeywimey

DAY = 24 * 60 * 60


def split_backronym(title: str) -> tuple[str, str, str] | None:
    """'Thievery, Bluff, Deceit' -> ('Thievery', 'Bluff', 'Deceit'). None if it isn't a T B D."""
    words = [word.strip(",.:;!?\"'()") for word in title.split()]
    if len(words) != 3 or not all(words):
        return None
    if [word[0].lower() for word in words] != ["t", "b", "d"]:
        return None
    return words[0], words[1], words[2]


def invent(titles: list[str], amount: int) -> list[str]:
    """Shuffle the words of old names into names that were never used."""
    parts = [part for part in map(split_backronym, titles) if part is not None]
    used = {tuple(word.lower() for word in part) for part in parts}
    pools = [sorted({part[k] for part in parts}) for k in range(3)]
    if min(len(pool) for pool in pools) < 2:
        return []

    names = []
    for _ in range(amount * 20):
        if len(names) == amount:
            break
        pick = tuple(random.choice(pool) for pool in pools)
        key = tuple(word.lower() for word in pick)
        if key in used:
            continue
        used.add(key)
        names.append(" ".join(pick))
    return names


def reigns(history: list[tuple[int, str]], now: int) -> list[tuple[int, str]]:
    """How long every name lasted, in seconds. The last name is still going."""
    ends = [date for date, _ in history[1:]] + [now]
    return [(end - date, title) for (date, title), end in zip(history, ends)]


def same_day(day: dt.date, year: int) -> dt.date:
    try:
        return day.replace(year=year)
    except ValueError:  # 29th of February
        return day.replace(year=year, day=28)


def days(seconds: int) -> str:
    n = seconds // DAY
    if n < 1:
        return "less than a day"
    return "1 day" if n == 1 else f"{n} days"


class Titles(commands.Cog, name="Server names"):
    """Looks back at every name the server ever had. The names are recorded in counter.py."""

    def __init__(self, bot: commands.Bot, db: aiosqlite.Connection):
        self.bot = bot
        self.db = db
        self.ping_priv = discord.AllowedMentions.none()

    async def history(self, guild_id: int) -> list[tuple[int, str]]:
        cur = await self.db.execute(
            """
            SELECT Date, Title FROM used_titles
            WHERE GuildID = (?)
            ORDER BY Date ASC, rowid ASC;
            """,
            [guild_id],
        )
        return [(row["Date"], row["Title"]) for row in await cur.fetchall()]

    @commands.command(aliases=["backronym"])
    @commands.guild_only()
    async def tbd(self, ctx: commands.Context, amount: int = 1):
        """Invents new server names out of the old ones. eg. !tbd 3"""
        bl.log(self.tbd, ctx)
        history = await self.history(ctx.guild.id)
        names = invent([title for _, title in history], min(max(amount, 1), 5))
        if not names:
            await ctx.reply(
                "I haven't seen enough names on this server to make up new ones."
            )
            return
        content = "How about...\n" + "\n".join(
            f"**{escape_markdown(name)}**" for name in names
        )
        await ctx.reply(content, allowed_mentions=self.ping_priv)

    @commands.command()
    @commands.guild_only()
    async def onthisday(self, ctx: commands.Context):
        """What was this server called on this day in earlier years?"""
        bl.log(self.onthisday, ctx)
        history = await self.history(ctx.guild.id)
        today = dt.datetime.fromtimestamp(timeywimey.right_now()).date()
        lines = []
        for year in range(today.year - 1, today.year - 30, -1):
            start = dt.datetime.combine(same_day(today, year), dt.time.min)
            start = int(start.timestamp())
            that_day = [title for date, title in history if start <= date < start + DAY]
            before = [(date, title) for date, title in history if date < start]
            if that_day:
                names = " → ".join(
                    f"**{escape_markdown(title)}**" for title in that_day
                )
                lines.append(f"{year}: {names}, named on that very day")
            elif before:
                date, title = before[-1]
                lines.append(
                    f"{year}: **{escape_markdown(title)}**, since <t:{date}:D>"
                )
            else:
                break  # Before the first recorded name
        if not lines:
            await ctx.reply("I don't know what this server was called a year ago.")
            return
        content = "On this day (in bot time) this server was called...\n" + "\n".join(
            lines
        )
        await ctx.reply(content, allowed_mentions=self.ping_priv)

    @commands.command(aliases=["namestats"])
    @commands.guild_only()
    async def names(self, ctx: commands.Context):
        """Statistics about all the names this server ever had."""
        bl.log(self.names, ctx)
        history = await self.history(ctx.guild.id)
        if not history:
            await ctx.reply("I haven't seen this server change its name yet.")
            return
        now = timeywimey.right_now()
        lasted = reigns(history, now)
        ranking = sorted(lasted, reverse=True)
        current, record = lasted[-1], ranking[0]

        first = history[0][0]
        every = (now - first) / len(history) / DAY
        data = [
            f"I have seen **{len(history)}** names since <t:{first}:D>, "
            f"a new one every {every:.1f} days on average."
        ]
        line = f"The current one, **{escape_markdown(current[1])}**, has lasted {days(current[0])}."
        if current == record and 1 < len(history):
            line += " That is the longest any name has survived!"
        data.append(line)

        data.append("")
        data.append("Longest reigns:")
        for k, (seconds, title) in enumerate(ranking[:3], 1):
            data.append(f"{k}. **{escape_markdown(title)}** ({days(seconds)})")

        parts = [part for _, title in history if (part := split_backronym(title))]
        if parts:
            data.append("")
            data.append("Favourite words:")
            for k, letter in enumerate("TBD"):
                words = Counter(part[k].lower() for part in parts).most_common(3)
                # Show a word the way it was spelled the first time
                spelled = {part[k].lower(): part[k] for part in reversed(parts)}
                top = ", ".join(
                    f"{escape_markdown(spelled[word])} (×{uses})"
                    for word, uses in words
                )
                data.append(f"**{letter}**: {top}")

        await ctx.reply("\n".join(data), allowed_mentions=self.ping_priv)
