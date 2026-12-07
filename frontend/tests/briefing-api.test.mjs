import { test } from "node:test";
import assert from "node:assert/strict";
import path from "node:path";
import { pathToFileURL } from "node:url";
const root = process.env.FINSIGHT_TEST_BUILD;
const { adaptBriefing, adaptHistory } = await import(pathToFileURL(path.join(root, "lib/briefing-adapter.js")).href);
const api = await import(pathToFileURL(path.join(root, "lib/briefing-api.js")).href);
const fixture = () => ({id: 11, created_at: "2026-12-08T00:29:00", market_data: [{ticker:"0126Z0",name:"삼성에피스홀딩스",current_price:375500,month_return:7.13,three_month_return:6.98,year_return:-27.09}], news_data:[{source:"연합뉴스",title:"뉴스",link:"https://example.com/news"}],macro_analysis:"",sector_analysis:"",interest_analysis:"",ai_summary:""});
test("legacy without metadata", () => assert.deepEqual(adaptBriefing(fixture()).metadata, {}));
test("metadata preserves explicit null and drops transient state", () => {
 const input = {...fixture(), trade_proposal:null, agent_status:{macro:"fallback"}, prefetched_interest:[]};
 assert.deepEqual(adaptBriefing(input).metadata, {trade_proposal:null,agent_status:{macro:"fallback"}});
});
test("mixed ticker", () => assert.equal(adaptBriefing(fixture()).market_data[0].ticker,"0126Z0"));
test("invalid ticker and nonfinite price", () => {
 for(const value of [{ticker:"0126Z0\n"},{ticker:"0126I0"},{current_price:Infinity}]) {const x=fixture();Object.assign(x.market_data[0],value);assert.throws(()=>adaptBriefing(x));}
});
test("invalid response shapes", () => {for(const value of [null,{}, {...fixture(),news_data:null},{...fixture(),id:0},{...fixture(),created_at:"bad"}])assert.throws(()=>adaptBriefing(value));});
test("unsafe news link",()=>{const x=fixture();x.news_data[0].link="javascript:alert(1)";assert.throws(()=>adaptBriefing(x));});
test("history",()=>assert.deepEqual(adaptHistory([{id:1,created_at:"2026-12-08"}]),[{id:1,created_at:"2026-12-08"}]));
test("latest 404 is empty",async(t)=>{t.mock.method(globalThis,"fetch",async()=>new Response(null,{status:404}));assert.equal(await api.getLatestBriefing(),null);});
test("configured URL and no-store",async(t)=>{const old=process.env.NEXT_PUBLIC_API_BASE_URL;process.env.NEXT_PUBLIC_API_BASE_URL="https://example.com/";try{t.mock.method(globalThis,"fetch",async(url,options)=>{assert.equal(url,"https://example.com/api/briefings/latest");assert.equal(options.cache,"no-store");return Response.json(fixture());});assert.equal((await api.getLatestBriefing()).id,11);}finally{if(old===undefined)delete process.env.NEXT_PUBLIC_API_BASE_URL;else process.env.NEXT_PUBLIC_API_BASE_URL=old;}});
test("POST failure not retried",async(t)=>{let calls=0;t.mock.method(globalThis,"fetch",async(url,options)=>{calls++;assert.equal(options.method,"POST");return new Response("internal secret",{status:503});});await assert.rejects(api.createBriefing(),e=>e.status===503&&!e.message.includes("secret"));assert.equal(calls,1);});
test("abort signal",async(t)=>{const c=new AbortController();c.abort();t.mock.method(globalThis,"fetch",async(_url,options)=>{assert.equal(options.signal.aborted,true);throw new DOMException("cancel","AbortError");});await assert.rejects(api.getLatestBriefing(c.signal),{name:"AbortError"});});
