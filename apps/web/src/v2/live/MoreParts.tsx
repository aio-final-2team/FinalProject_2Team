import { Link } from "react-router";
import { Back, Chev } from "./Icons";

export function Head({ title, sub, back = "전체", to = "/teacher/all", right }: { title: string; sub?: string; back?: string; to?: string; right?: React.ReactNode }) {
  return (
    <header className="hd">
      <div className="f1"><Link to={to} className="back"><Back />{back}</Link><h1>{title}</h1>{sub && <p className="sub num">{sub}</p>}</div>
      {right && <div className="acts" style={{ paddingTop: 32 }}>{right}</div>}
    </header>
  );
}
export function Group({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section>
      <p className="cap" style={{ fontWeight: 700, margin: "4px 2px 8px" }}>{title}</p>
      {children}
    </section>
  );
}
export const Row = ({ t, m, to, right }: { t: React.ReactNode; m?: React.ReactNode; to?: string; right?: React.ReactNode }) => {
  const inner = (<><div className="f1"><p className="t">{t}</p>{m && <p className="m num">{m}</p>}</div>{right}{to && <span className="chev"><Chev /></span>}</>);
  return to ? <Link to={to} className="li">{inner}</Link> : <div className="li">{inner}</div>;
};
