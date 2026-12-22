PRAGMA user_version=2;
CREATE TABLE package(uuid TEXT NOT NULL);
CREATE TABLE decks(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL,
    fonts INTEGER DEFAULT 0, owner INTEGER, paused INTEGER, shift INTEGER);
CREATE TABLE deck_limits(deck INTEGER PRIMARY KEY, new_limit INTEGER NOT NULL);
CREATE TABLE deck_shuffle(deck INTEGER PRIMARY KEY);
CREATE TABLE tree(parent INTEGER, child INTEGER, PRIMARY KEY(parent,child));
CREATE TABLE media(id INTEGER PRIMARY KEY, kind TEXT, data BLOB NOT NULL);
CREATE TABLE cards(id INTEGER PRIMARY KEY,
    front TEXT NOT NULL, back TEXT NOT NULL, question_audio INTEGER, answer_audio INTEGER);
CREATE TABLE card_state(id INTEGER PRIMARY KEY REFERENCES cards(id), deck INTEGER NOT NULL,
    state INTEGER DEFAULT 0, stability REAL DEFAULT 0, difficulty REAL DEFAULT 0,
    last INTEGER DEFAULT 0, due INTEGER DEFAULT 0, revision INTEGER DEFAULT 0);
CREATE INDEX queue ON card_state(deck,state,due,id);
CREATE TABLE reviews(id INTEGER PRIMARY KEY, card INTEGER, day INTEGER, answered INTEGER,
    rating INTEGER, first INTEGER, stability REAL, difficulty REAL, due INTEGER);
CREATE INDEX review_day ON reviews(day,first);
CREATE TABLE daily(day INTEGER PRIMARY KEY, total INTEGER NOT NULL, introduced INTEGER NOT NULL);
