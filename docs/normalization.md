# Normalization (1NF → 3NF / BCNF)

Notation: `X → Y` means X functionally determines Y. Keys are **bold**. A relation is in **BCNF** when the left side of every non-trivial FD is a superkey. BCNF implies 3NF, and 3NF implies 2NF.

## 1NF

- Every column is atomic. There are no lists, no comma-separated values and no repeating groups.
  - Map scores live in `segment_score` rows, one per segment and side, not in a "13-7,11-13" string.
  - A player's teams are rows of `contract`.
  - Metrics are rows of `player_match_stat`.
- Every table has a primary key.
- The only JSON columns are `audit_log.old_data/new_data`. They are an opaque snapshot of a row for the log, never queried relationally and never updated (the log is append-only). See the note at the end.

## Functional dependencies per table

### Catalogue

| Table | Key | Non-trivial FDs | NF |
|---|---|---|---|
| `discipline` | **discipline_id** | discipline_id → name, kind, players_per_side, segment_label, scoring_mode, allows_draw · name → discipline_id (candidate key) | BCNF (both determinants are keys) |
| `physical_sport` | **discipline_id** | discipline_id → governing_body, regulation_periods, period_minutes, required_surface, kind | BCNF |
| `esport_game` | **discipline_id** | discipline_id → publisher, game_version, platform, kind | BCNF |
| `sport_position` | **position_id** | position_id → discipline_id, name · (discipline_id, name) → position_id | BCNF |
| `esport_role` | **role_id** | role_id → discipline_id, name · (discipline_id, name) → role_id | BCNF |
| `metric_definition` | **metric_id** | metric_id → discipline_id, code, name, value_type, unit, min_value, max_value, higher_is_better · (discipline_id, code) → metric_id | BCNF |

*`kind` in the subtype tables.* `physical_sport.kind` is always `'PHYSICAL'`, so its value is determined by the empty set. That FD is satisfied trivially and its determinant (∅) is not a superkey. However, the attribute exists only so the composite foreign key `(discipline_id, kind)` can guarantee disjointness. It carries no information that could become inconsistent, because the CHECK constraint fixes it and the FK ties it to the supertype. We accept it as a deliberate **constraint column**. Without it, disjointness would need a trigger. The same reasoning applies to `physical_arena.kind`, `virtual_server.kind`, `athlete.kind` and `esport_player.kind`.

### Venues

| Table | Key | Non-trivial FDs | NF |
|---|---|---|---|
| `venue` | **venue_id** | venue_id → name, kind, timezone · name → venue_id | BCNF |
| `physical_arena` | **venue_id** | venue_id → city, country, address, capacity, surface_type, indoor | BCNF. `city → country` is **not** assumed: two cities share a name, e.g. Cologne. |
| `arena_opening_hours` | **(venue_id, day_of_week)** | (venue_id, day_of_week) → open_time, close_time | BCNF |
| `virtual_server` | **venue_id** | venue_id → ip_address, port, region, tick_rate, broadcast_channel · (ip_address, port) → venue_id | BCNF. `ip_address → region` is not an FD, because addresses are re-assigned. |

### People, clubs, rosters

| Table | Key | Non-trivial FDs | NF |
|---|---|---|---|
| `person` | **person_id** | person_id → first_name, last_name, birth_date, nationality | BCNF |
| `player` | **person_id** | person_id → kind | BCNF |
| `athlete` / `esport_player` | **person_id** | person_id → height_cm, dominant_side / gamertag · gamertag → person_id | BCNF |
| `official` | **person_id** | person_id → license_number, license_level · license_number → person_id | BCNF |
| `official_qualification` | **(person_id, discipline_id, duty)** | (person_id, discipline_id, duty) → qualified_since | BCNF |
| `app_user` | **user_id** | user_id → username, email, password_hash, role, person_id, is_active, created_at · username → user_id · email → user_id · person_id → user_id (when not NULL) | BCNF. All determinants are candidate keys. |
| `club_manager` | **(user_id, club_id)** | none (all-key) | BCNF |
| `club` | **club_id** | club_id → name, country, founded_year · name → club_id | BCNF |
| `team` | **team_id** | team_id → club_id, discipline_id, name, short_code · (club_id, discipline_id, name) → team_id | BCNF |
| `contract` | **contract_id** | contract_id → player_id, team_id, start_date, end_date, contract_type | BCNF. See *Temporal data* below. |
| `contract_athlete` | **contract_id** | contract_id → jersey_number, position_id | BCNF |
| `contract_esport` | **contract_id** | contract_id → role_id | BCNF |
| `transfer` | **transfer_id** | transfer_id → from_contract_id, to_contract_id, transfer_date, fee, currency · from_contract_id → transfer_id · to_contract_id → transfer_id | BCNF |

**Why jersey number and position are on the contract, not on the player.** A player wears #7 for one club and #23 after a transfer, and can change position. So the dependency is contract → jersey, not player → jersey. Storing it on `athlete` would violate 2NF in a "player-at-team" view and would lose the history.

**Why the gamertag is on `esport_player`.** A gamertag identifies the person across teams: person → gamertag. It is unique, which makes it a candidate key. The in-game role, by contrast, depends on the contract.

### Tournament engine

| Table | Key | Non-trivial FDs | NF |
|---|---|---|---|
| `tournament` | **tournament_id** | tournament_id → name, season, discipline_id, dates, status, prize_pool_total, currency, organizer_id · (name, season) → tournament_id | BCNF |
| `tournament_entry` | **(tournament_id, team_id)** | → registered_at | BCNF |
| `stage` | **stage_id** | stage_id → tournament_id, stage_order, name, format, best_of, points_* · (tournament_id, stage_order) → stage_id | BCNF |
| `stage_seed` | **(stage_id, team_id)** | → seed · (stage_id, seed) → team_id | BCNF (both determinants are keys) |
| `tournament_match` | **match_id** | match_id → all columns · (stage_id, bracket, round_number, bracket_position) → match_id | BCNF |
| `match_participant` | **(match_id, slot)** | → team_id · (match_id, team_id) → slot (for non-NULL team) | BCNF |
| `match_segment` | **(match_id, segment_number)** | → label, started_at, ended_at | BCNF |
| `segment_score` | **(match_id, segment_number, slot)** | → points | BCNF |
| `match_lineup` | **(match_id, person_id)** | → slot, is_starter | BCNF |
| `official_assignment` | **(match_id, person_id)** | → duty, assigned_by, assigned_at | BCNF |
| `match_event` | **event_id** | event_id → match_id, segment_number, slot, person_id, event_type, game_clock, note, recorded_by, recorded_at | BCNF |
| `player_match_stat` | **(match_id, person_id, metric_id)** | → value | BCNF |
| `prize_distribution` | **(tournament_id, placement)** | → share_pct | BCNF |
| `final_standing` | **(tournament_id, placement)** | → team_id · (tournament_id, team_id) → placement | BCNF |

## Redundancy that was deliberately *avoided*

1. **No discipline column on `tournament_match`, `tournament_entry`, `player_match_stat` or `stage_seed`.** The discipline of a match follows from match → stage → tournament → discipline. Copying `discipline_id` into `player_match_stat` would allow a declarative composite FK `(metric_id, discipline_id)`. The cost is a **transitive dependency** (match_id → discipline_id inside a table keyed by (match, person, metric)), which violates 3NF and can become inconsistent. We keep the schema in 3NF/BCNF and enforce "metric belongs to the match's discipline" with trigger **NX030**. The same choice applies to "team discipline = tournament discipline" (**NX050**).
2. **No stored match score.** The series or final score is computed by the view `v_match_score` from `segment_score`, according to `discipline.scoring_mode`: add up points, or count segments won. Storing `score1/score2` on the match would create the dependency (segments) → score and an update anomaly whenever a segment is corrected.
3. **No "current team" column on `player`.** The current roster is derived from `contract` by date (`v_current_roster`, `sp_roster_at`). A current-team column would depend on time and duplicate the contract data.
4. **No prize amount in `final_standing`.** amount = `prize_pool_total × share_pct / 100` is computed in `v_prize_awards`.

## Stored values that look derived but are not

- **`tournament_match.winner_slot` and `outcome`.** They are *decisions* recorded at certification. A forfeit, a walkover or an official ruling can declare a winner that the segment scores do not imply. So segments → winner is **not** a functional dependency of the real world, and storing the decision does not introduce redundancy. Normally it equals the derived score: `sp_certify_match` computes it from `v_match_score` unless a forfeit is given.
- **`tournament_match.winner_to_match_id`, `loser_to_match_id` and the slots.** These are the bracket wiring produced by the generator. They are facts about the bracket, not functions of other attributes.

## Temporal data

`contract(player_id, team_id, start_date, end_date)` is a valid-time relation. A player can hold several contracts with the same team over time, for example after leaving and coming back. That is why the key is a surrogate `contract_id` and not (player_id, team_id). The rule "one active contract per player and discipline at any date" is a constraint across rows. It cannot be expressed as a key, so trigger **NX041** enforces it. Transfers reference two contracts instead of copying team and player data. This keeps the history lossless and non-redundant.

## Audit log

`audit_log` is an append-only history table. It records *past states*, so by design it does not participate in the normalization of the operational schema.
- `match_id` is stored next to `row_key`. It is not a foreign key, because a log row must survive its subject, and it enables fast "history of match X" queries.
- `old_data/new_data` hold JSON snapshots.

Rows are never updated (trigger `trg_audit_bu`), so update anomalies cannot occur.
