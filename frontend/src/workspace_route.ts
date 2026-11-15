export const projectPages = ['documents','investigation','relations','reports'] as const;
export type ProjectPage = typeof projectPages[number];
export type WorkspaceRoute = {caseId:null;page:'projects'} | {caseId:string;page:ProjectPage};
export function routeHash(caseId:string|null,page:string='documents') {
 return caseId ? `#/projects/${encodeURIComponent(caseId)}/${page}` : '#/projects';
}
export function readRoute(hash:string):WorkspaceRoute {
 if(!hash || hash==='#/' || hash==='#/projects')return {caseId:null,page:'projects'};
 const match=/^#\/projects\/([^/]+)\/(documents|investigation|relations|reports)$/.exec(hash);
 if(!match)throw new Error('这个页面地址无法识别，请返回项目列表。');
 let caseId:string;
 try{caseId=decodeURIComponent(match[1])}catch{throw new Error('项目地址格式有误，请返回项目列表。')}
 return {caseId,page:match[2] as ProjectPage};
}
