# Design decisions

## 1. Generalization / specialization (table-per-subtype)

| Supertype | Subtypes | Constraint |
|---|---|---|
| `discipline` | `physical_sport`, `esport_game` | disjoint, total |
| `venue` | `physical_arena`, `virtual_server` | disjoint, total |
| `player` | `athlete`, `esport_player` | disjoint, total |
| `person` | `player`, `official` | overlapping, partial |

**Pattern.** Each subtype table uses the supertype's PK as its own PK and as an FK (shared primary key).

**Disjointness is declarative.**
- The supertype stores a discriminator `kind` and exposes `UNIQUE(id, kind)`.
- Each subtype stores a constant `kind` (`CHECK kind = 'ESPORT'`) and references `(id, kind)`.
- A basketball discipline (`kind = 'PHYSICAL'`) therefore cannot get an `esport_game` row: the FK fails.

**Why table-per-subtype.** The alternatives have drawbacks:
- A single table would need NULL-able subtype columns (IP address on an arena, capacity on a server).
- Table-per-concrete-class would duplicate common columns and break FKs that target "any venue". `tournament_match.venue_id` must reference both kinds.

Subtype-specific rules use the subtype data:
- Physical sports must be played at an arena whose surface matches `physical_sport.required_surface` (NX002, NX003).
- Arenas have opening hours (court availability, NX004).
- Esports may use a server *or* a LAN arena.

## 2. Weak entity: `match_segment`

A quarter, set, half or map has no identity outside its match. Its PK is `(match_id, segment_number)`: the owner's key plus the partial key. `segment_score` and `match_event` reference the composite key. The segment number is checked against the series length (`best_of`) for disciplines scored by segments won (NX017).

## 3. Aggregation: the Match

The relationship *Team competes in Match at Venue within Stage* is `tournament_match` plus its two `match_participant` slots. It is treated as one aggregate entity. Staff relate to the aggregate as a whole, not to one team:
- `official_assignment(match_id, person_id, duty)`: referees, casters, table officials.
- `match_lineup(match_id, person_id, slot)`: players fielded by a side.
- `match_event.recorded_by` → `official_assignment(match_id, person_id)`, so only assigned officials record events.

Triggers check qualification (NX013) and time conflicts (NX010, NX011, NX012).

## 4. Sport-agnostic engine

- `discipline.scoring_mode` decides the winner:
  - `POINTS_SUM` (basketball, football) adds up segment points;
  - `SEGMENTS_WON` (volleyball, Rocket League, Valorant) counts segments won.
- `v_match_score` derives the score, so it is never stored.
- `stage.format` + `sp_generate_bracket` generate:
  - round robin (circle method, a bye for odd counts);
  - single elimination (standard 1-vs-n seeding, byes for non-powers of two);
  - double elimination (upper and lower brackets plus a grand final, for power-of-two fields).
- Bracket advancement is stored as wiring (`winner_to_match_id`/`loser_to_match_id` + slot). `sp_certify_match` fills the next slots.
- Multi-tier events chain stages: `sp_seed_from_standings` seeds the knockout from the group standings.

## 5. Metrics without EAV hacks

`metric_definition` is a typed catalogue per discipline: type, unit, min/max, direction. `player_match_stat` holds one `DECIMAL` value per (match, player, metric):
- The FK to `match_lineup` guarantees the player actually played.
- Trigger NX030 guarantees the metric belongs to the match's discipline.
- NX031 enforces integer typing and ranges.

Adding a new discipline's statistics is just data (new rows), not a schema change.

## 6. Integrity, certification, audit

- **Double booking.** Intervals are half-open `[start, end)`. Venue booking locks the venue row (`SELECT … FOR UPDATE`), so concurrent transactions are serialized. Rescheduling re-checks the venue, the players, the officials and the teams.
- **Certification.** It requires:
  - an assigned REFEREE;
  - both sides known;
  - a decisive score (or a forfeit).

  After certification, BEFORE UPDATE/DELETE triggers on the match and on every child table raise NX020.
- **Audit.** AFTER triggers write a JSON before/after snapshot of every change to match data into `audit_log`, with `@app_user_id`, which Flask sets on each connection. The log itself is append-only.
- **Foreign keys use RESTRICT on purpose.** InnoDB cascades do not fire triggers, so a cascade would bypass both rules above.

## 7. Application

- Flask app factory, one blueprint per role: public, analytics, admin, manager, referee.
- Raw SQL with PyMySQL `%s` parameters only.
- Rule violations surface as `RuleViolation` with the `NXnnn` code and are shown as flash messages. The database stays the single source of truth for business rules.
- Passwords are hashed with werkzeug (scrypt). Flask-WTF provides CSRF protection on every POST. `role_required` enforces RBAC, and managers only see their own clubs.

## 8. Known simplifications

- Double elimination has no grand-final bracket reset.
- Time zones are stored per venue but times are kept as local `DATETIME`.
- A segment's events and stats are not reconciled against the score (e.g. goals vs GOAL events).
