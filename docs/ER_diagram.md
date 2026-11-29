# NexusArena – Entity-Relationship model

Two views of the same model:

1. **Conceptual (Chen-style) diagram.** It shows the mandatory E-R concepts: generalization/specialization, the weak entity and aggregation.
2. **Logical diagram.** Every table of `sql/01_schema.sql` with its keys and cardinalities, drawn as a Mermaid `erDiagram`.

How each concept maps to tables is explained in [design_decisions.md](design_decisions.md). The normal-form analysis is in [normalization.md](normalization.md).

---

## 1. Conceptual model

Diagram legend:
- Rectangles are entities.
- Hexagons are ISA (specialization) nodes. "d" means *disjoint*.
- `[[ ]]` marks the weak entity, with its partial key underlined in the text.
- The dashed box is the **aggregate** "Match".

```mermaid
flowchart TB
    %% ---------- Disciplines (ISA, disjoint, total) ----------
    DISC[Discipline<br/><u>discipline_id</u>, name, kind,<br/>players_per_side, scoring_mode]
    ISA1{{"ISA (d, total)"}}
    PHY[Physical_Sport<br/>governing_body, periods,<br/>required_surface]
    ESP[Esport_Game<br/>publisher, version, platform]
    DISC --- ISA1
    ISA1 --- PHY
    ISA1 --- ESP
    POS[Sport_Position] -- "defined for (N:1)" --- PHY
    ROLE[Esport_Role] -- "defined for (N:1)" --- ESP
    MET[Metric_Definition<br/>code, value_type, min/max] -- "measures (N:1)" --- DISC

    %% ---------- Venues (ISA, disjoint, total) ----------
    VEN[Venue<br/><u>venue_id</u>, name, kind]
    ISA2{{"ISA (d, total)"}}
    ARENA[Physical_Arena<br/>capacity, surface_type, city]
    SRV[Virtual_Server<br/>ip_address, port, tick_rate,<br/>broadcast_channel]
    VEN --- ISA2
    ISA2 --- ARENA
    ISA2 --- SRV
    HOURS[Arena_Opening_Hours] -- "court availability (N:1)" --- ARENA

    %% ---------- People (ISA) ----------
    PER[Person]
    ISA3{{"ISA (overlapping, partial)"}}
    PLY[Player<br/>kind]
    OFF[Official<br/>license]
    PER --- ISA3
    ISA3 --- PLY
    ISA3 --- OFF
    ISA4{{"ISA (d, total)"}}
    ATH[Athlete<br/>height, dominant side]
    EPL[Esport_Player<br/>gamertag]
    PLY --- ISA4
    ISA4 --- ATH
    ISA4 --- EPL
    OFF -- "qualified for (M:N, duty)" --- DISC

    %% ---------- Clubs, temporal rosters ----------
    CLUB[Club] -- "fields (1:N)" --- TEAM[Team]
    TEAM -- "plays (N:1)" --- DISC
    CON[Contract<br/>start_date, end_date] 
    PLY -- "signs (1:N)" --- CON
    CON -- "with (N:1)" --- TEAM
    TRF[Transfer<br/>fee, date] -- "from / to (1:1)" --- CON

    %% ---------- Tournament engine + aggregation ----------
    TOUR[Tournament] -- "of (N:1)" --- DISC
    TOUR -- "has (1:N)" --- STAGE[Stage<br/>format, best_of]
    TEAM -- "enters (M:N)" --- TOUR
    TEAM -- "seeded in (M:N, seed)" --- STAGE
    subgraph AGG [" Aggregate: MATCH = Match + Competes(Team) + At(Venue) "]
        direction TB
        MATCH[Match<br/>schedule, status, bracket wiring]
        COMP{{Competes<br/>slot 1 / 2}}
        MATCH --- COMP
    end
    STAGE -- "contains (1:N)" --- MATCH
    COMP --- TEAM
    MATCH -- "at (N:1)" --- VEN
    SEG[["Match_Segment (weak)<br/>partial key: segment_number"]]
    MATCH == "identifying: consists of (1:N)" === SEG
    SEG -- "scored (1:2)" --- SCORE[Segment_Score]

    %% relationships attached to the aggregate as a whole
    OFF -- "OFFICIATES (M:N, duty)" --- AGG
    PLY -- "LINED UP in (M:N)" --- AGG
    STAT[Player_Match_Stat<br/>value] -- "for lineup entry" --- AGG
    STAT -- "of metric" --- MET
    EVT[Match_Event] -- "recorded in / by official" --- AGG

    TOUR -- "distributes (1:N)" --- PRIZE[Prize_Distribution<br/>placement, share]
    TOUR -- "ranks (1:N)" --- FS[Final_Standing]
    USER[App_User<br/>role] -. "referee account (1:1)" .- OFF
    USER -. "manages (M:N)" .- CLUB
    AUD[(Audit_Log)] -. "written by triggers" .- MATCH
```

---

## 2. Logical model (all tables)

```mermaid
erDiagram
    discipline ||--o| physical_sport : "is a (kind=PHYSICAL)"
    discipline ||--o| esport_game : "is a (kind=ESPORT)"
    physical_sport ||--o{ sport_position : defines
    esport_game ||--o{ esport_role : defines
    discipline ||--o{ metric_definition : measures
    venue ||--o| physical_arena : "is a (kind=ARENA)"
    venue ||--o| virtual_server : "is a (kind=SERVER)"
    physical_arena ||--o{ arena_opening_hours : "open on"
    person ||--o| player : "is a"
    person ||--o| official : "is a"
    player ||--o| athlete : "is a (kind=ATHLETE)"
    player ||--o| esport_player : "is a (kind=ESPORT)"
    official ||--o{ official_qualification : holds
    discipline ||--o{ official_qualification : "for"
    person |o--o| app_user : "referee account"
    app_user ||--o{ club_manager : manages
    club ||--o{ club_manager : "managed by"
    club ||--o{ team : fields
    discipline ||--o{ team : "played in"
    player ||--o{ contract : signs
    team ||--o{ contract : employs
    contract ||--o| contract_athlete : "athlete details"
    contract ||--o| contract_esport : "esports details"
    sport_position ||--o{ contract_athlete : position
    esport_role ||--o{ contract_esport : role
    contract ||--o| transfer : "from"
    contract ||--o| transfer : "to"
    discipline ||--o{ tournament : "of"
    app_user ||--o{ tournament : organizes
    tournament ||--o{ tournament_entry : has
    team ||--o{ tournament_entry : enters
    tournament ||--o{ stage : "made of"
    stage ||--o{ stage_seed : seeds
    team ||--o{ stage_seed : "seeded as"
    stage ||--o{ tournament_match : contains
    venue ||--o{ tournament_match : hosts
    tournament_match |o--o{ tournament_match : "winner/loser advances to"
    tournament_match ||--|{ match_participant : "competes (2 slots)"
    team |o--o{ match_participant : "plays as"
    tournament_match ||--o{ match_segment : "consists of (weak)"
    match_segment ||--o{ segment_score : scored
    match_participant ||--o{ segment_score : "per side"
    match_participant ||--o{ match_lineup : fields
    player ||--o{ match_lineup : "lined up"
    tournament_match ||--o{ official_assignment : "officiated by"
    official ||--o{ official_assignment : assigned
    tournament_match ||--o{ match_event : records
    official_assignment ||--o{ match_event : "recorded by"
    match_segment |o--o{ match_event : "during"
    match_lineup ||--o{ player_match_stat : "stats of"
    metric_definition ||--o{ player_match_stat : "value of"
    official |o--o{ tournament_match : certifies
    tournament ||--o{ prize_distribution : distributes
    tournament_entry ||--o| final_standing : "placed"

    discipline {
        int discipline_id PK
        varchar name UK
        varchar kind "PHYSICAL|ESPORT, UK(id,kind)"
        tinyint players_per_side
        varchar segment_label
        varchar scoring_mode "POINTS_SUM|SEGMENTS_WON"
        bool allows_draw
    }
    physical_sport {
        int discipline_id PK,FK
        varchar kind "CHECK = PHYSICAL, FK(id,kind)"
        varchar governing_body
        tinyint regulation_periods
        smallint period_minutes
        varchar required_surface
    }
    esport_game {
        int discipline_id PK,FK
        varchar kind "CHECK = ESPORT, FK(id,kind)"
        varchar publisher
        varchar game_version
        varchar platform
    }
    sport_position {
        int position_id PK
        int discipline_id FK "UK(discipline_id,name)"
        varchar name
    }
    esport_role {
        int role_id PK
        int discipline_id FK "UK(discipline_id,name)"
        varchar name
    }
    metric_definition {
        int metric_id PK
        int discipline_id FK "UK(discipline_id,code)"
        varchar code
        varchar name
        varchar value_type "INTEGER|DECIMAL"
        varchar unit
        decimal min_value
        decimal max_value
        bool higher_is_better
    }
    venue {
        int venue_id PK
        varchar name UK
        varchar kind "ARENA|SERVER, UK(id,kind)"
        varchar timezone
    }
    physical_arena {
        int venue_id PK,FK
        varchar kind "CHECK = ARENA"
        varchar city
        char country
        varchar address
        int capacity
        varchar surface_type
        bool indoor
    }
    arena_opening_hours {
        int venue_id PK,FK
        tinyint day_of_week PK
        time open_time
        time close_time
    }
    virtual_server {
        int venue_id PK,FK
        varchar kind "CHECK = SERVER"
        varchar ip_address "UK(ip,port)"
        smallint port
        varchar region
        smallint tick_rate
        varchar broadcast_channel
    }
    person {
        int person_id PK
        varchar first_name
        varchar last_name
        date birth_date
        char nationality
    }
    player {
        int person_id PK,FK
        varchar kind "ATHLETE|ESPORT, UK(id,kind)"
    }
    athlete {
        int person_id PK,FK
        varchar kind "CHECK = ATHLETE"
        smallint height_cm
        varchar dominant_side
    }
    esport_player {
        int person_id PK,FK
        varchar kind "CHECK = ESPORT"
        varchar gamertag UK
    }
    official {
        int person_id PK,FK
        varchar license_number UK
        varchar license_level
    }
    official_qualification {
        int person_id PK,FK
        int discipline_id PK,FK
        varchar duty PK "REFEREE|CASTER|TABLE_OFFICIAL"
        date qualified_since
    }
    app_user {
        int user_id PK
        varchar username UK
        varchar email UK
        varchar password_hash
        varchar role "ADMIN|MANAGER|REFEREE|ANALYST"
        int person_id FK,UK
        bool is_active
    }
    club_manager {
        int user_id PK,FK
        int club_id PK,FK
    }
    club {
        int club_id PK
        varchar name UK
        char country
        smallint founded_year
    }
    team {
        int team_id PK
        int club_id FK "UK(club,discipline,name)"
        int discipline_id FK
        varchar name
        varchar short_code
    }
    contract {
        int contract_id PK
        int player_id FK
        int team_id FK
        date start_date
        date end_date "NULL = open"
        varchar contract_type
    }
    contract_athlete {
        int contract_id PK,FK
        tinyint jersey_number
        int position_id FK
    }
    contract_esport {
        int contract_id PK,FK
        int role_id FK
    }
    transfer {
        int transfer_id PK
        int from_contract_id FK,UK
        int to_contract_id FK,UK
        date transfer_date
        decimal fee
        char currency
    }
    tournament {
        int tournament_id PK
        varchar name "UK(name,season)"
        varchar season
        int discipline_id FK
        date start_date
        date end_date
        varchar status
        decimal prize_pool_total
        char currency
        int organizer_id FK
    }
    tournament_entry {
        int tournament_id PK,FK
        int team_id PK,FK
        datetime registered_at
    }
    stage {
        int stage_id PK
        int tournament_id FK "UK(tournament,stage_order)"
        tinyint stage_order
        varchar name
        varchar format "ROUND_ROBIN|SINGLE_ELIM|DOUBLE_ELIM"
        tinyint best_of
        tinyint points_win
        tinyint points_draw
        tinyint points_loss
    }
    stage_seed {
        int stage_id PK,FK
        int team_id PK,FK
        tinyint seed "UK(stage,seed)"
    }
    tournament_match {
        int match_id PK
        int stage_id FK "UK(stage,bracket,round,pos)"
        varchar bracket "GROUP|UPPER|LOWER|GRAND_FINAL"
        tinyint round_number
        tinyint bracket_position
        int venue_id FK
        datetime scheduled_start
        datetime scheduled_end
        varchar status
        tinyint winner_slot
        varchar outcome
        int winner_to_match_id FK
        tinyint winner_to_slot
        int loser_to_match_id FK
        tinyint loser_to_slot
        int certified_by FK
        datetime certified_at
    }
    match_participant {
        int match_id PK,FK
        tinyint slot PK "1|2"
        int team_id FK "NULL = TBD, UK(match,team)"
    }
    match_segment {
        int match_id PK,FK "owner"
        tinyint segment_number PK "partial key"
        varchar label
        datetime started_at
        datetime ended_at
    }
    segment_score {
        int match_id PK,FK
        tinyint segment_number PK,FK
        tinyint slot PK,FK
        smallint points
    }
    match_lineup {
        int match_id PK,FK
        int person_id PK,FK
        tinyint slot FK
        bool is_starter
    }
    official_assignment {
        int match_id PK,FK
        int person_id PK,FK
        varchar duty
        int assigned_by FK
        datetime assigned_at
    }
    match_event {
        int event_id PK
        int match_id FK
        tinyint segment_number FK
        tinyint slot FK
        int person_id FK
        varchar event_type
        varchar game_clock
        varchar note
        int recorded_by FK "FK(match,recorded_by) -> official_assignment"
        datetime recorded_at
    }
    player_match_stat {
        int match_id PK,FK
        int person_id PK,FK "FK(match,person) -> match_lineup"
        int metric_id PK,FK
        decimal value
    }
    prize_distribution {
        int tournament_id PK,FK
        tinyint placement PK
        decimal share_pct
    }
    final_standing {
        int tournament_id PK,FK
        tinyint placement PK
        int team_id FK "UK(tournament,team)"
    }
    audit_log {
        bigint audit_id PK
        varchar table_name
        varchar row_key
        int match_id
        varchar action
        json old_data
        json new_data
        int changed_by
        varchar db_user
        timestamp changed_at
    }
```

### Cardinalities worth noting

| Relationship | Cardinality | Enforced by |
|---|---|---|
| Discipline → subtype | exactly one subtype row (disjoint) | composite FK `(discipline_id, kind)` + `CHECK kind = …` |
| Match → sides | exactly 2 (`slot` ∈ {1,2}) | PK `(match_id, slot)` + CHECK |
| Match → segments | 0..N, identified by owner | weak entity PK `(match_id, segment_number)` |
| Player → contracts per discipline | at most one active at any date | trigger NX041 |
| Official ↔ Match | M:N with a duty, on the aggregate | `official_assignment` + triggers NX011/NX013 |
| Stat → (match, player) | the player must be in that match's lineup | FK `(match_id, person_id)` → `match_lineup` |
| Stat → metric | the metric's discipline must equal the match's discipline | trigger NX030 |
