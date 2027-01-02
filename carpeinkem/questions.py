"""A small question for each day, mostly about gratitude, for people who don't know what to write in their journal.

Answers are journal lines like any other, and each keeps the question it answers: see journal.py. The question itself says
nothing about the person. It's the same one for everybody, on the Journal page and on paper.

New ones should fit any day, a bad one too, so they don't say "today" and don't assume a family, a job or good health.
Each has to be answerable in a line. Add them at the end: the order decides the day.
"""
from __future__ import annotations

from datetime import date

from .languages import say

QUESTIONS = (
    "What made you smile?",
    "Who made your day a little easier?",
    "What's something small you'd miss if it were gone?",
    "What tasted really good?",
    "What did you get to do at your own pace?",
    "Which song are you glad exists?",
    "What did someone say that stayed with you?",
    "What's something you own that has served you well?",
    "What was the coziest moment?",
    "What went better than you expected?",
    "Who would you like to thank, and for what?",
    "What's something beautiful you noticed?",
    "What did you learn?",
    "What's a place you're glad you know?",
    "What are you glad you didn't have to do?",
    "What made you laugh?",
    "What's one thing your body did for you?",
    "What problem do you no longer have?",
    "Which part of the day would you do again?",
    "What's something a stranger did that was kind?",
    "What are you looking forward to?",
    "What did you nearly walk past without noticing?",
    "What's a smell you love?",
    "What are you proud of, however small?",
    "Who are you glad you met?",
    "What gave you a bit of energy?",
    "What's something in your home that makes it feel like yours?",
    "What did you have enough of?",
    "Which book, show or game are you grateful for?",
    "What got you through a hard moment?",
    "What was the quietest part of the day?",
    "What's a skill you're glad you have?",
    "What did the sky or the weather do that you liked?",
    "What's something you once wished for and have now?",
    "What was worth the wait?",
    "What kind thing did you do for someone?",
    "What's a memory that still warms you up?",
    "What did you finish?",
    "What's the best thing you drank?",
    "What could you count on?",
    "Who taught you something you still use?",
    "What's a tradition you're fond of?",
    "What surprised you in a good way?",
    "What's something ordinary that felt special?",
    "What animal or plant are you glad is around?",
    "What did you let go of?",
    "What's a sound you like hearing?",
    "Which invention made your day easier?",
    "What did you do just for you?",
    "What's something about this season you enjoy?",
    "Who do you feel at ease with?",
    "What felt soft, warm or comfortable?",
    "What's a mistake you're glad you made?",
    "What did you say yes to?",
    "What did you say no to, and were glad about?",
    "What's something you made or fixed?",
    "What's a compliment you still remember?",
    "What color stood out?",
    "What are you glad to have behind you?",
    "What was easier than it used to be?",
    "What's a meal you'd happily have again?",
    "Who made you feel welcome?",
    "What did you see from a window?",
    "What's something you're curious about?",
    "What helped you slow down?",
    "What's a piece of advice you're glad you took?",
    "What did you share?",
    "What's something about where you live that you like?",
    "What's something you changed your mind about?",
    "What was the best five minutes?",
    "What are you glad you kept?",
    "Who would you like to hear from?",
    "What's something you did that was brave?",
    "What made things a little lighter?",
    "What's something free that you enjoyed?",
    "What did you do well?",
    "What's a word or phrase you like?",
    "What's something you'd like to remember about this week?",
    "What did you do for the first time in a while?",
    "What's something about yourself you've come to like?",
    "What's a picture you're glad you took?",
    "What are you glad you started?",
    "Who do you admire, and why?",
    "What felt like a treat?",
    "What's something you understood better?",
    "What light did you like, like the sun, a lamp or a candle?",
    "What went right without anyone noticing?",
    "What's something old that you still love?",
    "What did you do that future you will be glad about?",
    "What was a good use of your time?",
    "What's something you'd recommend to a friend?",
    "What did someone do without being asked?",
    "What's a childhood thing you still enjoy?",
    "What are you glad you asked?",
    "What moment would make a good photo?",
    "What's something you get to choose for yourself?",
    "What did you rest from?",
    "What's one good thing about right now?",
    "What did you find funny that nobody else might?",
    "Who are you glad is in the world?",
    "What's something you've gotten better at?",
)


def question_for(day: date) -> str:
    return say(QUESTIONS[day.toordinal() % len(QUESTIONS)])


def every_question() -> list[str]:
    """In the language of whoever is asking."""
    return list(map(say, QUESTIONS))
