import { useState } from "react";
import { day } from "../../format";
import { Button, Empty, Skeleton } from "../ui";
import { useOutside, type Company } from "./useOutside";

const compact = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 2 });
const whole = new Intl.NumberFormat("en-US");

/** Sector, industry, market cap, P/E, dividend yield, next earnings, employees, website and the description. */
export default function CompanyTab({ symbolId, currency }: { symbolId: number; currency: string }) {
  const o = useOutside<Company>(symbolId, "company");
  const [more, setMore] = useState(false);
  if (o.status === "loading") return <Skeleton lines={5} />;
  const c = o.data;
  const fields: [string, React.ReactNode][] = [];
  if (c) {
    if (c.sector) fields.push(["Sector", c.sector]);
    if (c.industry) fields.push(["Industry", c.industry]);
    if (c.market_cap != null) fields.push(["Market cap", `${compact.format(c.market_cap)} ${currency}`]);
    if (c.pe != null) fields.push(["P/E (trailing)", c.pe.toFixed(1)]);
    // Yahoo already gives the yield as a percent.
    if (c.dividend_yield != null) fields.push(["Dividend yield", `${c.dividend_yield}%`]);
    if (c.next_earnings) fields.push(["Next earnings", day(c.next_earnings)]);
    if (c.employees != null) fields.push(["Employees", whole.format(c.employees)]);
    if (c.website) {
      const href = /^https?:\/\//i.test(c.website) ? c.website : `https://${c.website}`;
      fields.push(["Website", <a href={href} target="_blank" rel="noopener noreferrer">{c.website.replace(/^https?:\/\/(www\.)?/i, "").replace(/\/$/, "")}</a>]);
    }
  }
  if (!c || (fields.length === 0 && !c.description)) {
    return <Empty title="Company details aren't available from Yahoo for this stock." />;
  }
  return (
    <div className="stock-company">
      {fields.length > 0 && (
        <dl className="company-fields">
          {fields.map(([k, v]) => <div key={k}><dt className="faint">{k}</dt><dd>{v}</dd></div>)}
        </dl>
      )}
      {c.description && (
        <div>
          <p className={`company-desc${more ? "" : " clamp"}`}>{c.description}</p>
          <Button kind="quiet" size="sm" aria-expanded={more} onClick={() => setMore(!more)}>{more ? "Less" : "More"}</Button>
        </div>
      )}
    </div>
  );
}
