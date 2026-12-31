"""A daily reading for each sign of the zodiac, just for fun.

They're written for this site, so no outside service is asked and nobody's sign leaves the server. A sign gets
the same one all day, no two signs get the same one on a day, and none comes back until all the others have been.
"""
from __future__ import annotations

from datetime import date

SIGNS = {
    "aries": ("Aries", "March 21 to April 19"), "taurus": ("Taurus", "April 20 to May 20"),
    "gemini": ("Gemini", "May 21 to June 20"), "cancer": ("Cancer", "June 21 to July 22"),
    "leo": ("Leo", "July 23 to August 22"), "virgo": ("Virgo", "August 23 to September 22"),
    "libra": ("Libra", "September 23 to October 22"), "scorpio": ("Scorpio", "October 23 to November 21"),
    "sagittarius": ("Sagittarius", "November 22 to December 21"), "capricorn": ("Capricorn", "December 22 to January 19"),
    "aquarius": ("Aquarius", "January 20 to February 18"), "pisces": ("Pisces", "February 19 to March 20"),
}

READINGS = (
    "Start with the thing you've been avoiding. It's smaller than it looks from here.",
    "Someone notices your effort today, even if they forget to say so.",
    "Leave a gap in your plans. Something better may want the space.",
    "A short message to an old friend goes further than you expect.",
    "Your patience pays off, but not before it's tested once more.",
    "Say yes to the odd invitation. The stories come from those.",
    "Today favors finishing over starting. Close one open loop.",
    "You already know the answer. Asking again won't change it.",
    "A small kindness finds its way back to you by evening.",
    "Take the longer way home. There's something worth seeing on it.",
    "Let someone else have the last word. You'll enjoy the quiet.",
    "An idea you gave up on deserves a second look.",
    "Your energy is contagious today. Be careful what you're spreading.",
    "Rest counts as progress. Treat it like an appointment.",
    "Something lost turns up, probably in the second place you look.",
    "Ask one more question than usual. The good part comes after it.",
    "A change of plans works in your favor. Try not to look too pleased.",
    "The stars suggest a snack. Who are we to argue?",
    "Speak plainly and you'll save yourself a week of guessing.",
    "Someone needs your sense of humor more than your advice.",
    "Tidy one drawer. You'll feel strangely powerful.",
    "Trust your first impression, then check it over lunch.",
    "A good day to learn the name of something you see all the time.",
    "Your calm is the strongest thing in the room. Lend it out.",
    "Don't confuse busy with important. One of them can wait.",
    "A compliment is heading your way. Practice saying thank you.",
    "The slow approach wins today, and it's nicer to look at too.",
    "You're closer than you think. Look back at how far you've come.",
    "Let the phone ring out once. The world will cope.",
    "A conversation you've been dreading goes better than you rehearsed.",
    "Curiosity leads somewhere good this afternoon. Follow it a little.",
    "Set one boundary today and watch how little falls apart.",
    "Your taste is excellent today. Pick the music.",
    "Something you planted a while ago is about to show.",
    "Forgive a small thing. It was getting heavy anyway.",
    "Today rewards the early start, or at least a confident late one.",
    "Write it down. Future you is grateful and slightly forgetful.",
    "An unexpected laugh resets the whole day. Stay near funny people.",
    "Make room on your wall, your shelf or your mind for something new.",
    "Good news travels slowly today. Give it until evening.",
    "Your stubborn streak is useful for once. Aim it well.",
    "Ask for help before you need it. It feels better that way round.",
    "Wear the good socks. There's no occasion, and that's the point.",
    "What feels like a detour is the route. Enjoy the view.",
    "Listen for what isn't being said, then ask about it gently.",
    "Today is lighter than yesterday. Carry less to match.",
    "Your instincts and your to-do list disagree. Hear them both out.",
    "Someone will take your side without being asked.",
    "Fix one tiny thing that has annoyed you for months.",
    "Being early gives you ten quiet minutes. Spend them on nothing.",
    "A little mystery suits you today. No need to explain everything.",
    "Share the credit and you'll end up with more of it.",
    "Water something: a plant, a friendship or yourself.",
    "Your next good idea arrives while you're doing the dishes.",
    "Be brave for about twenty seconds. That's usually enough.",
    "An old habit is ready to go. Wave it off kindly.",
    "You'll be right about something small. Resist the victory lap.",
    "Make the plan, then hold it loosely.",
    "A stranger's good mood is up for grabs. Smile first.",
    "End the day the way you'd like tomorrow to begin.",
)


def reading_for(sign: str, day: date) -> tuple[str, str]:
    """The name of the sign, and what it gets today."""
    # Signs are five readings apart, so each has its own, and all of them move on by one every day.
    return SIGNS[sign][0], READINGS[(day.toordinal() + 5 * list(SIGNS).index(sign)) % len(READINGS)]
