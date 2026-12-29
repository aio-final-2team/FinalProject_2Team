// [TEST] Node 24. 비교판의 실제 식단표 함수와 번호 풀이 훅. 서버 응답만 고정한다.
import { readFileSync } from "node:fs";
import { stripTypeScriptTypes } from "node:module";
import { runInNewContext } from "node:vm";
import { join } from "node:path";
const directory = process.argv[2];
const source = readFileSync(join(directory, "meals.ts"), "utf8");
const media = readFileSync(join(directory, "media.tsx"), "utf8");
const hook = media.slice(media.indexOf("export function useAllergyNames"),media.indexOf("export const ALLERGY_RE"));
const plain = stripTypeScriptTypes((source+"\n"+hook).replace(/^import .*;$/gm,"").replace(/^export /gm,""));
const scope = {useDocuments:()=>({data:[scope.doc]}),useQuery:({enabled})=>({data:enabled ? scope.doc : undefined})};
runInNewContext(plain, scope);
const cases=JSON.parse(readFileSync(0,"utf8"));
const result={};
for (const {id,input:v} of cases) {
  scope.doc={id,title:v.title,doc_type:v.doc_type,status:"active",effective_from:v.from,chunks:[{content:v.body}]};
  const doc=scope.doc;
  const upper=new Date(v.from);
  upper.setUTCDate(upper.getUTCDate()+62);
  result[id]={
    parsed:scope.parseMenu(v.body,Number(v.from.slice(0,4))),
    days:scope.weekMeals(doc.doc_type==="menu"?[doc]:[],v.from,upper.toISOString().slice(0,10)),
    names:scope.useAllergyNames()
  };
}
process.stdout.write(JSON.stringify(result));
