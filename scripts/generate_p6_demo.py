"""Regenerate clearly labeled synthetic demonstration fixtures, never user cases."""
from pathlib import Path
import shutil
root=Path(__file__).resolve().parent.parent
out=root/'fixtures/demo/p6';out.mkdir(parents=True,exist_ok=True)
p3=root/'fixtures/demo/p3'
def write(folder,name,text):
 p=out/folder/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(text,encoding='utf-8')
for name in ('招标模板.txt','甲投标文件.txt','乙投标文件.txt','甲报价.csv','乙报价.csv','history.csv'):
 p=out/'AB_综合'/name;p.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(p3/name,p)
base='投标人须依照招标要求执行现场安全管理及质量控制流程并按照规范编制验收资料和项目实施记录。'
write('CD_模板反例','招标模板.txt',base)
write('CD_模板反例','C投标文件.txt',base+'\n项目经理：李明\n联系电话：4001234567')
write('CD_模板反例','D投标文件.txt',base+'\n项目经理：王宁\n联系电话：4001234567')
write('EF_主体缺口','招标模板.txt',base)
write('EF_主体缺口','E投标文件.txt','项目经理：赵林\n统一社会信用代码：91310000123456789X\n联系电话：13912340001')
write('EF_主体缺口','F投标文件.txt','项目经理：赵林\n统一社会信用代码：91310000123456788X\n联系电话：13912340002')
write('EF_主体缺口','F不完整报价.csv','清单编码,规格,报价\nH01,规格一,100\n')
write('AB_综合','补充模板_第二轮.txt',(p3/'甲投标文件.txt').read_text(encoding='utf-8').splitlines()[1])
write('HOLDOUT_独立','招标模板.txt','申请单位应提交组织实施安排、安全作业制度与现场验收材料并确保合同履约要求。')
shared='设备安装阶段采用分区验收编号七一六并在每月第二周开展异地复核和联合登记。'
write('HOLDOUT_独立','G投标文件.txt',shared+'\n项目经理：周雨')
write('HOLDOUT_独立','H投标文件.txt',shared+'\n项目经理：陈风')
write('HOLDOUT_独立','G报价.csv','清单编码,规格,单位,报价,币种,税口径,类别\n'+''.join(f'H{i},设备{i},台,{i*170},CNY,含税,普通\n' for i in range(1,7)))
write('HOLDOUT_独立','H报价.csv','清单编码,规格,单位,报价,币种,税口径,类别\n'+''.join(f'H{i},设备{i},台,{i*187},CNY,含税,普通\n' for i in range(1,7)))
write('', 'GROUND_TRUTH.md', '''# 合成演示材料（非真实案件）\n\n- AB 综合：甲乙相同特殊文本候选；六项报价固定比例；主体同名与联系电话只能作为待核实线索。history.csv 包含可验证的 Cardinal H1。补充模板只在第二轮上传，用于解释特殊文本并保留旧复核。\n- CD 模板反例：仅共享模板正文，不能作为非模板文本候选；400 客服号码应排除。\n- EF 主体缺口：项目经理同名但统一社会信用代码不同，不能合并为同一主体；F 报价字段不足，不得当作无风险。\n- HOLDOUT 独立：G/H 与 AB 使用不同名称、金额、段落；预期特殊文本候选和六项 1.1 比例。保留独立展示，不据此调整阈值或声称真实准确率。\n\n文件、人物、号码、代码与投标数据均为合成，不指向真实项目或主体。\n''')
print('已生成合成演示材料：',out)
