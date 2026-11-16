/** Reviewed user copy. Internal statuses, tool names and exceptions never render. */
export const overviewCopy={
 loading:'正在读取项目检查记录…',
 loadFailed:'总览暂时无法加载，请稍后刷新。已有材料和检查记录仍保留。',
 rowsChanged:'结果可能已更新，无法读取此页。请刷新总览后再查看。',
 demoLoading:'正在读取演示案例…',
 demoFailed:'演示案例暂时无法加载，请稍后重试。',
 demoActionFailed:'操作暂未完成，已有材料会保留。请稍后重试或关闭后重新查看。',
 demoStatusFailed:'任务状态暂时无法读取，关闭后可重新查看。',
};
export function currencyLabel(value:string){return ({CNY:'人民币（CNY）',USD:'美元（USD）',EUR:'欧元（EUR）'} as Record<string,string>)[value]||value}
