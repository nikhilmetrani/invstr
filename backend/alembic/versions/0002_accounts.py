"""accounts: many paper accounts, per-account settings, order ticket columns

Revision ID: 0002
Revises: 0001
"""
import sqlalchemy as sa

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

# Plan 1 global settings that become per-account columns: kv key -> (column, default)
_KV_TO_COLUMN = {
    "risk_pct": ("risk_pct", "1.0"),
    "concentration_pct": ("concentration_pct", "10.0"),
    "stop_pct": ("stop_pct", "10"),
    "commission_per_trade": ("commission_per_trade", "0"),
    "fx_charge_pct": ("fx_fee_value", "1.5"),
}
_LEGACY_TABLES = ("cash_entries", "positions", "orders", "account_snapshots")
_CANCEL_NOTE = "cancelled by upgrade: re-place from the order ticket"


def _fk(col: str, target: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint([col], [target])


def upgrade() -> None:
    bind = op.get_bind()

    op.create_table(
        "accounts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("platform", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("(CURRENT_TIMESTAMP)"),
                  nullable=False),
        sa.Column("risk_pct", sa.String(), nullable=False),
        sa.Column("concentration_pct", sa.String(), nullable=False),
        sa.Column("stop_pct", sa.String(), nullable=False),
        sa.Column("commission_per_trade", sa.String(), nullable=False),
        sa.Column("fx_fee_kind", sa.String(), nullable=False),
        sa.Column("fx_fee_value", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    op.create_table(
        "account_strategies",
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("strategy_id", sa.Integer(), nullable=False),
        _fk("account_id", "accounts.id"), _fk("strategy_id", "strategies.id"),
        sa.PrimaryKeyConstraint("account_id", "strategy_id"),
    )
    op.create_table(
        "account_flows",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("amount_cad", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("note", sa.String(), nullable=False),
        _fk("account_id", "accounts.id"),
        sa.PrimaryKeyConstraint("id"),
    )

    # Account 1 exists iff there is Plan 1 data to own (a fresh DB gets it from seed()).
    kv = {k: v for k, v in bind.exec_driver_sql("SELECT key, value FROM settings")}
    has_data = any(
        bind.exec_driver_sql(f"SELECT 1 FROM {t} LIMIT 1").first() for t in _LEGACY_TABLES
    ) or any(k in kv for k in _KV_TO_COLUMN)
    if has_data:
        vals = {col: kv.get(key, default) for key, (col, default) in _KV_TO_COLUMN.items()}
        bind.execute(
            sa.text(
                "INSERT INTO accounts (id, name, platform, risk_pct, concentration_pct, stop_pct,"
                " commission_per_trade, fx_fee_kind, fx_fee_value) VALUES (1, 'Paper account', '',"
                " :risk_pct, :concentration_pct, :stop_pct, :commission_per_trade, 'PCT',"
                " :fx_fee_value)"
            ),
            vals,
        )
        bind.exec_driver_sql(
            "INSERT INTO account_strategies (account_id, strategy_id) SELECT 1, id FROM strategies"
        )
        for key in _KV_TO_COLUMN:
            bind.execute(sa.text("DELETE FROM settings WHERE key = :k"), {"k": key})

    # cash_entries
    with op.batch_alter_table("cash_entries") as b:
        b.add_column(sa.Column("account_id", sa.Integer(), nullable=True))
    op.execute("UPDATE cash_entries SET account_id = 1")
    with op.batch_alter_table("cash_entries") as b:
        b.alter_column("account_id", existing_type=sa.Integer(), nullable=False)
        b.create_foreign_key("fk_cash_entries_account", "accounts", ["account_id"], ["id"])

    # positions
    with op.batch_alter_table("positions") as b:
        b.add_column(sa.Column("account_id", sa.Integer(), nullable=True))
        b.add_column(sa.Column("source", sa.String(), nullable=False, server_default="APP"))
        b.alter_column("stop_price", existing_type=sa.String(), nullable=True)
    op.execute("UPDATE positions SET account_id = 1")
    with op.batch_alter_table("positions") as b:
        b.alter_column("account_id", existing_type=sa.Integer(), nullable=False)
        b.create_foreign_key("fk_positions_account", "accounts", ["account_id"], ["id"])

    # trades
    with op.batch_alter_table("trades") as b:
        b.add_column(sa.Column("buy_commission_alloc", sa.String(), nullable=False,
                               server_default="0"))

    op.create_table(
        "signal_actions",
        sa.Column("signal_id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("position_id", sa.Integer(), nullable=True),
        _fk("signal_id", "signals.id"), _fk("account_id", "accounts.id"),
        _fk("position_id", "positions.id"),
        sa.PrimaryKeyConstraint("signal_id", "account_id"),
    )

    # signals: ACTED/SKIPPED become per-account SignalAction rows; new partial unique indexes
    op.execute(
        "INSERT INTO signal_actions (signal_id, account_id, status, position_id) "
        "SELECT id, 1, status, position_id FROM signals WHERE status IN ('ACTED', 'SKIPPED')"
    )
    op.execute("UPDATE signals SET status = 'NEW' WHERE status IN ('ACTED', 'SKIPPED')")
    # Rebuilt without the old unnamed UNIQUE, which batch mode cannot drop by name.
    op.create_table(
        "signals_new",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("run_date", sa.Date(), nullable=False),
        sa.Column("strategy_id", sa.Integer(), nullable=False),
        sa.Column("symbol_id", sa.Integer(), nullable=False),
        sa.Column("side", sa.String(), nullable=False),
        sa.Column("close", sa.String(), nullable=False),
        sa.Column("indicator_value", sa.Float(), nullable=True),
        sa.Column("rank_score", sa.Float(), nullable=False),
        sa.Column("late", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("position_id", sa.Integer(), nullable=True),
        _fk("position_id", "positions.id"), _fk("strategy_id", "strategies.id"),
        _fk("symbol_id", "symbols.id"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.execute(
        "INSERT INTO signals_new SELECT id, run_date, strategy_id, symbol_id, side, close,"
        " indicator_value, rank_score, late, status, position_id FROM signals"
    )
    op.drop_table("signals")
    op.rename_table("signals_new", "signals")
    op.create_index("uq_signals_buy", "signals", ["run_date", "strategy_id", "symbol_id"],
                    unique=True, sqlite_where=sa.text("side = 'BUY'"))
    op.create_index("uq_signals_sell", "signals", ["run_date", "strategy_id", "position_id"],
                    unique=True, sqlite_where=sa.text("side = 'SELL'"))

    # orders: legacy PENDING orders are auto-sized and have no share count, so cancel them
    op.execute(
        f"UPDATE orders SET status = 'CANCELLED', note = '{_CANCEL_NOTE}' "
        "WHERE status = 'PENDING'"
    )
    with op.batch_alter_table("orders") as b:
        b.add_column(sa.Column("account_id", sa.Integer(), nullable=True))
        b.add_column(sa.Column("shares", sa.Integer(), nullable=False, server_default="0"))
        b.add_column(sa.Column("order_type", sa.String(), nullable=False,
                               server_default="MARKET"))
        b.add_column(sa.Column("limit_price", sa.String(), nullable=True))
        b.add_column(sa.Column("tif", sa.String(), nullable=False, server_default="DAY"))
        b.add_column(sa.Column("stop_mode", sa.String(), nullable=False, server_default="NONE"))
        b.add_column(sa.Column("stop_value", sa.String(), nullable=True))
        b.drop_column("risk_pct")
        b.drop_column("concentration_pct")
    op.execute("UPDATE orders SET account_id = 1")
    with op.batch_alter_table("orders") as b:
        b.alter_column("account_id", existing_type=sa.Integer(), nullable=False)
        b.create_foreign_key("fk_orders_account", "accounts", ["account_id"], ["id"])

    # account_snapshots: PK (account_id, date)
    op.create_table(
        "account_snapshots_new",
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("total_cad", sa.String(), nullable=False),
        sa.Column("net_deposits_cad", sa.String(), nullable=False),
        sa.Column("usd_cad", sa.String(), nullable=False),
        sa.Column("stale_fx", sa.Boolean(), nullable=False),
        _fk("account_id", "accounts.id"),
        sa.PrimaryKeyConstraint("account_id", "date"),
    )
    op.execute(
        "INSERT INTO account_snapshots_new SELECT 1, date, total_cad, net_deposits_cad, usd_cad,"
        " stale_fx FROM account_snapshots"
    )
    op.drop_table("account_snapshots")
    op.rename_table("account_snapshots_new", "account_snapshots")

    # init_db runs migrations with FK enforcement off (table rebuilds); verify before commit.
    if bind.exec_driver_sql("PRAGMA foreign_key_check").first() is not None:
        raise RuntimeError("0002 left foreign key violations")


def downgrade() -> None:
    raise NotImplementedError("0002 is a one-way migration (accounts)")
