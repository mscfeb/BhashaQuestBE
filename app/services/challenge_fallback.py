from datetime import date

from app.services.challenge_generator import ChallengeDraft, LANGUAGE_CODES


# English word, meaning, Hindi, Kannada, Telugu, Marathi.
CHALLENGES = (
    ("In the kitchen", (
        ("water", "A liquid people drink", "पानी", "ನೀರು", "నీరు", "पाणी"),
        ("cup", "A small container for drinking", "कप", "ಕಪ್", "కప్పు", "कप"),
        ("drink", "To swallow a liquid", "पीना", "ಕುಡಿಯುವುದು", "తాగడం", "पिणे"),
    )),
    ("At the market", (
        ("market", "A place where people buy and sell things", "बाज़ार", "ಮಾರುಕಟ್ಟೆ", "మార్కెట్", "बाजार"),
        ("fruit", "A sweet or sour part of a plant that people eat", "फल", "ಹಣ್ಣು", "పండు", "फळ"),
        ("buy", "To get something by paying for it", "खरीदना", "ಖರೀದಿಸುವುದು", "కొనడం", "खरेदी करणे"),
    )),
    ("Taking the bus", (
        ("bus", "A large vehicle that carries passengers", "बस", "ಬಸ್", "బస్సు", "बस"),
        ("ticket", "Proof that you can take a ride or enter a place", "टिकट", "ಟಿಕೆಟ್", "టికెట్", "तिकीट"),
        ("bus stop", "A place where passengers get on or off a bus", "बस स्टॉप", "ಬಸ್ ನಿಲ್ದಾಣ", "బస్ స్టాప్", "बस थांबा"),
    )),
)


def fallback_challenge(day: date) -> ChallengeDraft:
    topic, words = CHALLENGES[day.toordinal() % len(CHALLENGES)]
    return ChallengeDraft.model_validate({
        "topic": topic,
        "words": [
            {
                "english_word": word,
                "english_meaning": meaning,
                "translations": {
                    code: {"translated_word": translation}
                    for code, translation in zip(LANGUAGE_CODES, (word, *translations), strict=True)
                },
            }
            for word, meaning, *translations in words
        ],
    })
