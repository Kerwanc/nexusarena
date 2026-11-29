"""WTForms definitions (validation + CSRF through Flask-WTF)."""

from flask_wtf import FlaskForm
from wtforms import (
    BooleanField,
    DateField,
    DateTimeLocalField,
    DecimalField,
    EmailField,
    IntegerField,
    PasswordField,
    SelectField,
    StringField,
    TextAreaField,
)
from wtforms.validators import (
    URL,
    DataRequired,
    Email,
    EqualTo,
    InputRequired,
    IPAddress,
    Length,
    NumberRange,
    Optional,
)


class LoginForm(FlaskForm):
    username = StringField("Username", validators=[DataRequired(), Length(max=40)])
    password = PasswordField("Password", validators=[DataRequired()])


class RegisterForm(FlaskForm):
    username = StringField("Username", validators=[DataRequired(), Length(min=3, max=40)])
    email = EmailField("E-mail", validators=[DataRequired(), Email(), Length(max=120)])
    password = PasswordField("Password", validators=[DataRequired(), Length(min=8, max=128)])
    confirm = PasswordField("Repeat password", validators=[DataRequired(), EqualTo("password")])


class UserForm(FlaskForm):
    username = StringField("Username", validators=[DataRequired(), Length(min=3, max=40)])
    email = EmailField("E-mail", validators=[DataRequired(), Email(), Length(max=120)])
    password = PasswordField("Initial password", validators=[DataRequired(), Length(min=8, max=128)])
    role = SelectField(
        "Role",
        choices=[
            ("ANALYST", "Analyst / spectator"),
            ("MANAGER", "Team manager"),
            ("REFEREE", "Referee / match admin"),
            ("ADMIN", "Admin / organizer"),
        ],
    )
    person_id = SelectField("Official (referees only)", coerce=int, validators=[Optional()])
    club_id = SelectField("Managed club (managers only)", coerce=int, validators=[Optional()])


class DisciplineForm(FlaskForm):
    name = StringField("Name", validators=[DataRequired(), Length(max=60)])
    kind = SelectField("Kind", choices=[("PHYSICAL", "Physical sport"), ("ESPORT", "Esport game")])
    players_per_side = IntegerField("Players per side", validators=[DataRequired(), NumberRange(1, 15)])
    segment_label = StringField(
        "Segment label", validators=[DataRequired(), Length(max=20)], description="Quarter, Half, Set, Map, Game ..."
    )
    scoring_mode = SelectField(
        "Winner decided by",
        choices=[("POINTS_SUM", "Total points over segments"), ("SEGMENTS_WON", "Segments won (sets / maps)")],
    )
    allows_draw = BooleanField("Draws allowed in round robin")
    # physical_sport subtype
    governing_body = StringField("Governing body / publisher", validators=[DataRequired(), Length(max=80)])
    regulation_periods = IntegerField("Regulation periods", validators=[Optional(), NumberRange(1, 9)])
    period_minutes = IntegerField("Period length (min)", validators=[Optional(), NumberRange(1, 200)])
    required_surface = StringField("Required surface", validators=[Optional(), Length(max=30)])
    # esport_game subtype
    game_version = StringField("Game version", validators=[Optional(), Length(max=30)])
    platform = StringField("Platform", validators=[Optional(), Length(max=30)])


class MetricForm(FlaskForm):
    code = StringField("Code", validators=[DataRequired(), Length(max=30)])
    name = StringField("Name", validators=[DataRequired(), Length(max=60)])
    value_type = SelectField("Type", choices=[("INTEGER", "Integer"), ("DECIMAL", "Decimal")])
    unit = StringField("Unit", validators=[Optional(), Length(max=20)])
    min_value = DecimalField("Minimum", default=0, places=3, validators=[Optional()])
    max_value = DecimalField("Maximum", places=3, validators=[Optional()])
    higher_is_better = BooleanField("Higher is better", default=True)


class VenueForm(FlaskForm):
    name = StringField("Name", validators=[DataRequired(), Length(max=80)])
    kind = SelectField("Kind", choices=[("ARENA", "Physical arena"), ("SERVER", "Virtual server")])
    timezone = StringField("Time zone", default="UTC", validators=[DataRequired(), Length(max=40)])
    city = StringField("City", validators=[Optional(), Length(max=60)])
    country = StringField("Country (ISO-2)", validators=[Optional(), Length(min=2, max=2)])
    address = StringField("Address", validators=[Optional(), Length(max=160)])
    capacity = IntegerField("Capacity", validators=[Optional(), NumberRange(1, 500000)])
    surface_type = StringField("Surface", validators=[Optional(), Length(max=30)])
    indoor = BooleanField("Indoor", default=True)
    open_time = StringField("Opens (HH:MM, every day)", default="09:00", validators=[Optional()])
    close_time = StringField("Closes (HH:MM)", default="23:00", validators=[Optional()])
    ip_address = StringField("IP address", validators=[Optional(), IPAddress(ipv4=True, ipv6=True)])
    port = IntegerField("Port", validators=[Optional(), NumberRange(1, 65535)])
    region = StringField("Region", validators=[Optional(), Length(max=20)])
    tick_rate = IntegerField("Tick rate", validators=[Optional(), NumberRange(1, 1000)])
    broadcast_channel = StringField("Broadcast channel URL", validators=[Optional(), URL(), Length(max=160)])


class TournamentForm(FlaskForm):
    name = StringField("Name", validators=[DataRequired(), Length(max=100)])
    season = StringField("Season", validators=[DataRequired(), Length(max=9)])
    discipline_id = SelectField("Discipline", coerce=int)
    start_date = DateField("Start date", validators=[DataRequired()])
    end_date = DateField("End date", validators=[DataRequired()])
    prize_pool_total = DecimalField("Prize pool", default=0, places=2, validators=[NumberRange(0)])
    currency = StringField("Currency", default="EUR", validators=[DataRequired(), Length(min=3, max=3)])


class StageForm(FlaskForm):
    name = StringField("Stage name", validators=[DataRequired(), Length(max=60)])
    format = SelectField(
        "Format",
        choices=[
            ("ROUND_ROBIN", "Round robin"),
            ("SINGLE_ELIM", "Single elimination"),
            ("DOUBLE_ELIM", "Double elimination"),
        ],
    )
    best_of = SelectField("Best of", coerce=int, choices=[(1, "1"), (3, "3"), (5, "5"), (7, "7")])
    points_win = IntegerField("Points for a win", default=3, validators=[NumberRange(0, 10)])
    points_draw = IntegerField("Points for a draw", default=1, validators=[NumberRange(0, 10)])
    points_loss = IntegerField("Points for a loss", default=0, validators=[NumberRange(0, 10)])


class GenerateBracketForm(FlaskForm):
    venue_id = SelectField("Venue", coerce=int)
    first_start = DateTimeLocalField("First match", format="%Y-%m-%dT%H:%M", validators=[DataRequired()])
    slot_minutes = IntegerField("Slot length (minutes)", default=120, validators=[NumberRange(10, 600)])
    gap_days = IntegerField("Days between rounds", default=1, validators=[NumberRange(0, 30)])


class ScheduleForm(FlaskForm):
    venue_id = SelectField("Venue", coerce=int)
    scheduled_start = DateTimeLocalField("Start", format="%Y-%m-%dT%H:%M", validators=[DataRequired()])
    scheduled_end = DateTimeLocalField("End", format="%Y-%m-%dT%H:%M", validators=[DataRequired()])


class AssignOfficialForm(FlaskForm):
    person_id = SelectField("Official", coerce=int)
    duty = SelectField(
        "Duty", choices=[("REFEREE", "Referee"), ("CASTER", "Caster"), ("TABLE_OFFICIAL", "Table official")]
    )


class PlayerForm(FlaskForm):
    first_name = StringField("First name", validators=[DataRequired(), Length(max=60)])
    last_name = StringField("Last name", validators=[DataRequired(), Length(max=60)])
    birth_date = DateField("Birth date", validators=[Optional()])
    nationality = StringField("Nationality (ISO-2)", validators=[Optional(), Length(min=2, max=2)])
    height_cm = IntegerField("Height (cm)", validators=[Optional(), NumberRange(120, 250)])
    dominant_side = SelectField(
        "Dominant side",
        choices=[("", "-"), ("RIGHT", "Right"), ("LEFT", "Left"), ("BOTH", "Both")],
        validators=[Optional()],
    )
    gamertag = StringField("Gamertag", validators=[Optional(), Length(max=40)])


class ContractForm(FlaskForm):
    player_id = SelectField("Player", coerce=int)
    start_date = DateField("Start date", validators=[DataRequired()])
    end_date = DateField("End date (optional)", validators=[Optional()])
    contract_type = SelectField("Type", choices=[("PERMANENT", "Permanent"), ("LOAN", "Loan"), ("TRIAL", "Trial")])
    jersey_number = IntegerField("Jersey number", validators=[Optional(), NumberRange(0, 99)])
    position_id = SelectField("Position", coerce=int, validators=[Optional()])
    role_id = SelectField("In-game role", coerce=int, validators=[Optional()])


class TransferForm(ContractForm):
    fee = DecimalField("Transfer fee", default=0, places=2, validators=[NumberRange(0)])
    currency = StringField("Currency", default="EUR", validators=[DataRequired(), Length(min=3, max=3)])


class EndContractForm(FlaskForm):
    end_date = DateField("End date", validators=[DataRequired()])


class SegmentForm(FlaskForm):
    label = StringField("Label", validators=[DataRequired(), Length(max=40)])
    points1 = IntegerField("Side 1", validators=[InputRequired(), NumberRange(0, 999)], default=0)
    points2 = IntegerField("Side 2", validators=[InputRequired(), NumberRange(0, 999)], default=0)


class EventForm(FlaskForm):
    event_type = SelectField(
        "Event",
        choices=[
            (c, c.replace("_", " ").title())
            for c in (
                "GOAL",
                "FOUL",
                "CARD_YELLOW",
                "CARD_RED",
                "SUBSTITUTION",
                "TIMEOUT",
                "INJURY",
                "TECH_PAUSE",
                "PROTEST",
                "NOTE",
            )
        ],
    )
    segment_number = SelectField("Segment", coerce=int, validators=[Optional()])
    person_id = SelectField("Player", coerce=int, validators=[Optional()])
    game_clock = StringField("Clock", validators=[Optional(), Length(max=10)])
    note = TextAreaField("Note", validators=[Optional(), Length(max=200)])


class PrizeForm(FlaskForm):
    placement = IntegerField("Placement", validators=[DataRequired(), NumberRange(1, 64)])
    share_pct = DecimalField("Share (%)", places=2, validators=[DataRequired(), NumberRange(0.01, 100)])
