"""Facts that Wikidata lacks, kept in one place so they are easy to check.

Scientific names are used instead of IDs wherever possible. The build stops if one is missing.
"""

# Domestic animals that Wikidata leaves out of the family tree -> the group they belong to.
PET_PARENTS = {
    "Q144": "Canis",  # dog
    "Q146": "Felis",  # cat
    "Q830": "Bos",  # cattle
    "Q7368": "Ovis",  # sheep
    "Q726": "Equus",  # horse
}

# Kind of breed on Wikidata -> the animal it is a breed of (an ID or a scientific name).
BREED_PARENTS = {
    "Q39367": "Q144", "Q38547": "Q144", "Q7228510": "Q144",  # dog
    "Q43577": "Q146", "Q15446690": "Q146",  # cat
    "Q1160573": "Q726",  # horse
    "Q12045585": "Q830", "Q21521438": "Q830",  # cattle
    "Q15622363": "Q7368",  # sheep
    "Q15304943": "Q780", "Q50318633": "Q780", "Q53779045": "Q780",  # chicken
    "Q15622387": "Q2934",  # goat
    "Q18786396": "Q787",  # pig
    "Q12045584": "Oryctolagus cuniculus", "Q244190": "Oryctolagus cuniculus",  # rabbit
    "Q15623573": "Columba livia",  # pigeon
    "Q59453852": "Anser anser",  # goose
    "Q61901018": "Equus asinus",  # donkey
    "Q110536225": "Anas platyrhynchos",  # duck
    "Q110529992": "Meleagris gallopavo",  # turkey
    "Q110532675": "Bubalus bubalis",  # water buffalo
    "Q20011823": "Serinus canaria",  # canary
    "Q110529959": "Cavia porcellus",  # guinea pig
}  # fmt: skip

# Everyday words -> the scientific group that fits best.
EVERYDAY = {
    "ant": "Formicidae", "wasp": "Vespidae", "butterfly": "Papilionoidea",
    "moth": "Lepidoptera", "beetle": "Coleoptera", "fly": "Diptera", "mosquito": "Culicidae",
    "dragonfly": "Odonata", "grasshopper": "Caelifera", "cricket": "Gryllidae",
    "cockroach": "Blattodea", "termite": "Termitoidae", "ladybug": "Coccinellidae",
    "spider": "Araneae", "scorpion": "Scorpiones", "tick": "Ixodida",
    "crab": "Brachyura", "shrimp": "Caridea", "lobster": "Nephropidae", "snail": "Gastropoda",
    "jellyfish": "Scyphozoa", "coral": "Anthozoa",
    "starfish": "Asteroidea", "sponge": "Porifera", "earthworm": "Lumbricidae",
    "shark": "Selachimorpha", "salmon": "Salmonidae",
    "frog": "Anura", "salamander": "Urodela", "snake": "Serpentes",
    "turtle": "Testudines", "crocodile": "Crocodylidae", "dinosaur": "Dinosauria",
    "bird": "Aves", "owl": "Strigiformes", "eagle": "Accipitridae", "parrot": "Psittaciformes",
    "penguin": "Spheniscidae", "duck": "Anatidae", "hummingbird": "Trochilidae",
    "mammal": "Mammalia", "bear": "Ursidae", "whale": "Cetacea", "dolphin": "Delphinidae",
    "seal": "Phocidae", "bat": "Chiroptera", "rodent": "Rodentia", "rabbit": "Leporidae",
    "ape": "Hominoidea", "primate": "Primates", "elephant": "Elephantidae",
    "rhinoceros": "Rhinocerotidae", "deer": "Cervidae", "antelope": "Antilopinae",
    "kangaroo": "Macropodidae", "big cat": "Panthera", "squirrel": "Sciuridae",
    "insect": "Insecta", "reptile": "Reptilia", "amphibian": "Amphibia", "marsupial": "Marsupialia",
    "arachnid": "Arachnida", "crustacean": "Crustacea", "mollusc": "Mollusca",
    "hedgehog": "Erinaceinae", "otter": "Lutrinae", "worm": "Annelida",
}  # fmt: skip

# Everyday groups that are not one group in science. Each has a Wikidata ID, or its own ID where
# Wikidata has no matching animal, and the scientific groups that together make it up. So "types
# of fish" finds sharks and salmon but not birds.
TOGETHER = {
    "Q152": ("Fish", ["Actinopterygii", "Chondrichthyes", "Agnatha", "Sarcopterygii"]),
    "Q7391": (
        "Bee",
        ["Apidae", "Halictidae", "Megachilidae", "Andrenidae", "Colletidae", "Melittidae",
         "Stenotritidae"],
    ),
    "Q15879": ("Lizard", ["Autarchoglossa", "Gekkota", "Iguania", "Dibamidae"]),
    "Q40152": (
        "Octopus",
        ["Octopodidae", "Cirrata", "Megaleledonidae", "Enteroctopodidae", "Argonautoidea",
         "Amphitretidae", "Bathypolypodidae", "Eledonidae"],
    ),
    "group-monkey": (
        "Monkey",
        ["Cercopithecoidea", "Pitheciidae", "Callitrichidae", "Cebidae", "Atelidae", "Aotidae"],
    ),
    "group-fox": ("Fox", ["Vulpes", "Urocyon", "Lycalopex", "Cerdocyon", "Otocyon"]),
    "Q6495741": ("Ray", ["Batoidea"]),
    "group-squid": ("Squid", ["Oegopsida", "Myopsida"]),
    "group-mite": ("Mite", ["Trombidiformes", "Sarcoptiformes", "Mesostigmata", "Opilioacarida"]),
}  # fmt: skip

# Wikipedia articles about everyday words. Wikidata does not link them to a scientific group, so
# they are fetched by title. Those under MAIN also give the group its name and popularity.
MAIN_ARTICLES = {
    "Snake": "Serpentes", "Butterfly": "Papilionoidea", "Crab": "Brachyura",
    "Elephant": "Elephantidae", "Monkey": "group-monkey", "Fox": "group-fox",
    "Squid": "group-squid", "Mite": "group-mite",
}  # fmt: skip
MORE_ARTICLES = {
    "Moth": "Lepidoptera", "Whale": "Cetacea", "Dolphin": "Delphinidae", "Wasp": "Vespidae",
    "Eagle": "Accipitridae", "Worm": "Annelida", "Shrimp": "Caridea", "Snail": "Gastropoda",
    "Jellyfish": "Scyphozoa", "Coral": "Anthozoa", "Rabbit": "Leporidae", "Hare": "Leporidae",
    "Duck": "Anatidae", "Kangaroo": "Macropodidae", "Antelope": "Antilopinae",
    "Grasshopper": "Caelifera", "Cricket (insect)": "Gryllidae", "Dragonfly": "Odonata",
    "Cockroach": "Blattodea", "Crow": "Corvus", "Tuna": "Thunnus", "Salmon": "Salmonidae",
    "Big cat": "Panthera", "Zebra": "Equus", "Slug": "Gastropoda", "Clam": "Bivalvia",
    "Vulture": "Accipitridae", "Hawk": "Accipitridae", "Toad": "Anura", "Newt": "Salamandridae",
}  # fmt: skip
