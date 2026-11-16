export const projectPages = ['overview','documents','investigation','reports'] as const;
export type ProjectPage = typeof projectPages[number] | 'relations';
export type WorkspaceRoute = {caseId:null;page:'projects'} | {caseId:string;page:ProjectPage;fileId?:string; snapshotKey?:string;entryKey?:string;filter?:string;listPages?:Record<string,number>};
export function routeHash(caseId:string|null,page:string='documents',fileId?:string) {
 if(!caseId)return '#/projects';
 const path=page==='relations'?'investigation/relations':page;
 return `#/projects/${encodeURIComponent(caseId)}/${path}${page==='documents'&&fileId?'?file='+encodeURIComponent(fileId):''}`;
}
export function investigationHash(caseId:string,snapshotKey?:string,entryKey?:string,filter='',pages:Record<string,number>={}) {
 const path=routeHash(caseId,'investigation')+(snapshotKey&&entryKey?'/results/'+encodeURIComponent(snapshotKey)+'/'+encodeURIComponent(entryKey):'');
 const query=new URLSearchParams();if(filter)query.set('filter',filter);
 const listPages=Object.fromEntries(Object.entries(pages).filter(([key,value])=>key.startsWith('list-page:')&&value>0));
 if(Object.keys(listPages).length)query.set('pages',JSON.stringify(listPages));
 return path+(query.size?'?'+query.toString():'');
}
export function readRoute(hash:string):WorkspaceRoute {
 if(!hash || hash==='#/' || hash==='#/projects')return {caseId:null,page:'projects'};
 const [path,queryText]=hash.split('?');
 const match=/^#\/projects\/([^/]+)\/(overview|documents|investigation(?:\/relations)?|relations|reports)(?:\/results\/([^/]+)\/([^/]+))?$/.exec(path);
 if(!match)throw new Error('这个页面地址无法识别，请返回项目列表。');
 try{
  const caseId=decodeURIComponent(match[1]),page=match[2]==='investigation/relations'?'relations':match[2] as ProjectPage,query=new URLSearchParams(queryText);
  const allowed=page==='documents'?['file']:page==='investigation'?['filter','pages']:[];
  let invalidQuery=false;query.forEach((_value,key)=>{if(!allowed.includes(key))invalidQuery=true});
  if(invalidQuery||(match[3]&&page!=='investigation'))throw Error();
  const route:WorkspaceRoute={caseId,page};if(query.has('file'))route.fileId=query.get('file')!;
  if(match[3]){route.snapshotKey=decodeURIComponent(match[3]);route.entryKey=decodeURIComponent(match[4])}
  if(query.has('filter'))route.filter=query.get('filter')!;
  if(query.has('pages')){const pages=JSON.parse(query.get('pages')!);if(!pages||Array.isArray(pages)||typeof pages!=='object'||Object.entries(pages).some(([k,v])=>!k.startsWith('list-page:')||!Number.isInteger(v)||Number(v)<0))throw Error();route.listPages=pages}
  return route;
 }catch{throw new Error('项目地址格式有误，请返回项目列表。')}
}
