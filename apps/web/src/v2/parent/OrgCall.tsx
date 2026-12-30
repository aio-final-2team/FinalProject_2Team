import { Link } from "react-router";
import { useOrgPhone } from "@/api/orgPhone";
import { Ic } from "./ParentV2Layout";

/** 원에 전화하기 한 줄. 번호가 없는 원에서는 어디서 찾을지 말해 준다. 아직 모르면(불러오는 중·실패) 아무 말도 하지 않는다 */
export function OrgCallRow() {
  const { data: phone } = useOrgPhone();
  if (phone === undefined) return null;
  const body = <><span className="ibx" aria-hidden="true">{Ic.call}</span><div className="grow"><p className="t">원에 전화하기</p><p className="d">{phone ?? "아직 원 전화번호가 없어요. 가정통신문에 적힌 번호를 봐 주세요."}</p></div><span className="chv" aria-hidden="true">{Ic.chev}</span></>;
  return phone ? <a className="li" href={`tel:${phone.replace(/\D/g, "")}`}>{body}</a> : <Link className="li" to="/parent/all/docs">{body}</Link>;
}

export function OrgCallCard() {
  if (useOrgPhone().data === undefined) return null;
  return <div className="card flush"><div className="list"><OrgCallRow /></div></div>;
}
