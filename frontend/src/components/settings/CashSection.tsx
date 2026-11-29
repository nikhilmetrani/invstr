import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { convert, deposit, type AccountDashboard, type Currency } from "../../api";
import { priceIn } from "../../format";
import { Button } from "../ui";
import Icon from "../Icon";
import SinglePick from "../SinglePick";
import { SECTION_TITLES } from "./settingsForm";
import { SettingsSection } from "./Section";

/** Balances, then the deposit and convert forms. They act at once and are not part of Save. */
export default function CashSection({ id, account }: { id: number; account?: AccountDashboard }) {
  const qc = useQueryClient();
  const [amt, setAmt] = useState("");
  const [cAmt, setCAmt] = useState("");
  const [dir, setDir] = useState<"CAD-USD" | "USD-CAD">("CAD-USD");
  const refresh = () => { for (const k of ["summary", "dashboard", "ledger"]) qc.invalidateQueries({ queryKey: [k] }); };
  const dep = useMutation({ mutationFn: () => deposit(id, amt), onSuccess: () => { setAmt(""); refresh(); } });
  const conv = useMutation({
    mutationFn: () => {
      const [from_ccy, to_ccy] = dir.split("-") as Currency[];
      return convert(id, { from_ccy, to_ccy, amount: cAmt, amount_is: "from" });
    },
    onSuccess: () => { setCAmt(""); refresh(); },
  });
  return (
    <SettingsSection id="cash" title={SECTION_TITLES.cash} description="Takes effect straight away and shows in Activity. Not part of Save.">
      {account && (
        <div className="bal">
          <div><div className="l">CAD cash</div><div className="v num">{priceIn(account.cad_cash, "CAD")}</div></div>
          <div><div className="l">USD cash</div><div className="v num">{priceIn(account.usd_cash, "USD")}</div></div>
          <div><div className="l">Free to spend</div><div className="v num">{priceIn(account.buying_power.CAD, "CAD")}</div></div>
        </div>
      )}
      <form className="row" onSubmit={(e) => { e.preventDefault(); if (amt) dep.mutate(); }}>
        <label>Deposit (CAD) <input type="number" step="any" min="0" aria-label="Deposit amount" value={amt}
          onChange={(e) => setAmt(e.target.value)} /></label>
        <Button kind="primary" type="submit" disabled={dep.isPending}><Icon name="plus" />Deposit</Button>
      </form>
      {dep.isError && <p className="error" role="alert">{dep.error.message}</p>}
      {dep.isSuccess && <p className="muted">Deposited.</p>}
      <form className="row" onSubmit={(e) => { e.preventDefault(); if (cAmt) conv.mutate(); }}>
        <span>Convert</span>
        <SinglePick<typeof dir> size="inline" label="Direction" value={dir} onChange={setDir}
          options={[{ value: "CAD-USD", label: "CAD to USD" }, { value: "USD-CAD", label: "USD to CAD" }]} />
        <input type="number" step="any" min="0" aria-label="Convert amount" value={cAmt} onChange={(e) => setCAmt(e.target.value)} />
        <Button kind="primary" type="submit" disabled={conv.isPending}><Icon name="refresh" />Convert</Button>
      </form>
      {conv.isError && <p className="error" role="alert">{conv.error.message}</p>}
      {conv.isSuccess && <p className="muted">Converted.</p>}
    </SettingsSection>
  );
}
