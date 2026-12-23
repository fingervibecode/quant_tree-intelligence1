"""11SKILL intelligence center.

The analytical rules of the eleven skills in the open-source "day-trader-skill" project
(github.com/Jakeschincariol/day-trader-skill, MIT licence, (c) 2026 Jake Schincariol) re-implemented as QTI
research modules. Each module keeps the published rule of its skill (opening-range breakout on closed 5-minute
bars, the opening-range-midpoint stop, the 10,000-replay Time Machine with seed 19, the 8-K item tags, the XBRL
quarter table, the House PTR index...) but runs on QTI's own data layer, writes nothing to disk outside QTI's
database and never places an order. See THIRD_PARTY_NOTICES.md for the licence text.

PAPER TRADING / RESEARCH ONLY. No module here can buy or sell anything.
"""
