export const projectPages = ['documents','investigation','reports'] as const;
export type ProjectPage = typeof projectPages[number] | 'relations';
export type WorkspaceRoute = {caseId:null;page:'projects'} | {caseId:string;page:ProjectPage;fileId?:string};
export function routeHash(caseId:string|null,page:string='documents',fileId?:string) {
 if(!caseId)return '#/projects';
 const path=page==='relations'?'investigation/relations':page;
 return `#/projects/${encodeURIComponent(caseId)}/${path}${page==='documents'&&fileId?'?file='+encodeURIComponent(fileId):''}`;
}
export function readRoute(hash:string):WorkspaceRoute {
 if(!hash || hash==='#/' || hash==='#/projects')return {caseId:null,page:'projects'};
 const match=/^#\/projects\/([^/]+)\/(documents|investigation(?:\/relations)?|relations|reports)(?:\?file=([^&]+))?$/.exec(hash);
 if(!match)throw new Error('这个页面地址无法识别，请返回项目列表。');
 let caseId:string,fileId:string|undefined;
 try{caseId=decodeURIComponent(match[1]);if(match[3])fileId=decodeURIComponent(match[3])}catch{throw new Error('项目地址格式有误，请返回项目列表。')}
 const page=match[2]==='investigation/relations'?'relations':match[2] as ProjectPage;
 if(fileId&&page!=='documents')throw new Error('这个页面地址无法识别，请返回项目列表。');
 return fileId?{caseId,page,fileId}:{caseId,page};
}
