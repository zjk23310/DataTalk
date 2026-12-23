import type { ErrorCode } from '../types';

export interface ErrorBehavior {
  code: string;
  title: string;
  badge: string;
  severity: 'refuse' | 'security' | 'warning' | 'danger';
  isRefuse: boolean;
  retryable: boolean;
  guidance: string;
  showExamples?: boolean;
  showColumns?: boolean;
  suggestReupload?: boolean;
}

export const EXAMPLE_QUESTIONS: string[] = [
  '已完成订单的销售总额是多少？',
  '各商品类别的销售额分别是多少？',
  '按月份展示销售额变化趋势。',
  '销售额最高的前五个商品是什么？',
  '哪个商品销量最高？',
  '已完成订单有多少笔？',
];

const ERROR_META_MAP: Record<ErrorCode, ErrorBehavior> = {
  OUT_OF_SCOPE: {
    code: 'OUT_OF_SCOPE',
    title: '问题超出当前分析范围',
    badge: '能力边界拒答',
    severity: 'refuse',
    isRefuse: true,
    retryable: false,
    guidance:
      '当前原型支持单张表的明细字段查看、筛选、汇总（求和/均值/计数/去重计数/最大/最小）、排序、数量限制和简单时间差分析，暂不支持预测、因果归因或跨表关联。你可以尝试下方示例问题：',
    showExamples: true,
  },
  NO_SUCH_FIELD: {
    code: 'NO_SUCH_FIELD',
    title: '数据表中缺少所需字段',
    badge: '字段缺失拒答',
    severity: 'refuse',
    isRefuse: true,
    retryable: false,
    guidance:
      '当前上传的数据不包含回答该问题所需的列。请参考下方已有字段调整问法，或前往“数据概览”确认字段名称。',
    showColumns: true,
  },
  UNSUPPORTED_FIELD: {
    code: 'UNSUPPORTED_FIELD',
    title: '所选字段不支持此类计算',
    badge: '字段类型拒答',
    severity: 'refuse',
    isRefuse: true,
    retryable: false,
    guidance:
      '文本类字段支持计数、去重计数与分组；数值字段支持求和、均值、最大值/最小值与排序；日期字段支持最大值/最小值、时间区间筛选与趋势统计。请调整指标或分组字段后重试。',
    showColumns: true,
  },
  NOT_ANALYZABLE: {
    code: 'NOT_ANALYZABLE',
    title: '无法将该问题解析为可靠分析',
    badge: '无法解析拒答',
    severity: 'refuse',
    isRefuse: true,
    retryable: false,
    guidance:
      '系统未能将问题映射为符合已确认口径的有效分析计划或查询，为避免给出错误结论已停止执行。建议补充具体字段名、时间范围或尝试示例问法。',
    showExamples: true,
  },
  NOT_SUPPORTED: {
    code: 'NOT_SUPPORTED',
    title: '当前分析组合暂不支持',
    badge: '能力限制',
    severity: 'warning',
    isRefuse: false,
    retryable: false,
    guidance:
      '当前执行器支持明细字段选择、筛选、聚合、排序、数量限制和时间差计算；例如按计算出的 duration_seconds 分组或计算时长后直接输出明细暂不支持，请调整分析步骤或问法后再试。',
  },
  INVALID_ARGUMENT: {
    code: 'INVALID_ARGUMENT',
    title: '请求参数或当前会话状态已失效',
    badge: '状态/参数无效',
    severity: 'warning',
    isRefuse: false,
    retryable: false,
    guidance:
      '单进程服务重启、替换新文件或超过 15 分钟都会使旧文件 ID 或澄清标识失效。如果是文件失效请重新上传 CSV / Excel，如果是澄清过期请重新发起提问。',
    suggestReupload: true,
  },
  POLICY_DENIED: {
    code: 'POLICY_DENIED',
    title: '查询已被只读安全策略拦截',
    badge: '安全策略拦截',
    severity: 'security',
    isRefuse: false,
    retryable: false,
    guidance:
      'DataTalk 后端仅允许单条只读 SELECT 查询，已自动阻止写入、删表、多语句或外部文件访问请求，数据表未被修改。',
  },
  TIMEOUT: {
    code: 'TIMEOUT',
    title: '查询或模型响应超时',
    badge: '执行超时',
    severity: 'warning',
    isRefuse: false,
    retryable: true,
    guidance:
      '本次请求超出了等待时限（模型或本地 DuckDB 执行预算）。你可以点击重试，或通过增加时间/范围等筛选条件缩小查询范围。',
  },
  EXECUTION_ERROR: {
    code: 'EXECUTION_ERROR',
    title: 'SQL 查询执行失败',
    badge: '执行错误',
    severity: 'danger',
    isRefuse: false,
    retryable: true,
    guidance:
      '生成的 SQL 或工具查询在 DuckDB 执行时出现类型或聚合错误，已拦截原始异常信息以保护数据隐私。建议简化问法或明确指定字段名后重试。',
    showColumns: true,
  },
  RESOURCE_EXCEEDED: {
    code: 'RESOURCE_EXCEEDED',
    title: '结果或查询超出本地资源限额',
    badge: '资源超限',
    severity: 'warning',
    isRefuse: false,
    retryable: false,
    guidance:
      '单次查询受限于内存 128 MB、最多返回 1000 行及 2 MiB 结果体积，超限时不会静默截断。请增加时间范围、筛选条件或按类别汇总后再问。',
  },
  DEPENDENCY_UNAVAILABLE: {
    code: 'DEPENDENCY_UNAVAILABLE',
    title: '模型服务或后端连接暂不可用',
    badge: '依赖不可用',
    severity: 'danger',
    isRefuse: false,
    retryable: true,
    guidance:
      '无法连接本地后端或云端 LLM 接口。请检查后端服务是否运行、项目根目录 .env 中的模型地址与密钥是否正确，稍后重试。',
  },
};

export function getErrorBehavior(code: string | undefined, httpStatus?: number): ErrorBehavior {
  if (code && code in ERROR_META_MAP) {
    const base = ERROR_META_MAP[code as ErrorCode];
    if (code === 'INVALID_ARGUMENT' && httpStatus === 404) {
      return {
        ...base,
        title: '当前数据文件已失效，请重新上传',
        guidance:
          '后端为单进程内存存储，服务重启或上传新文件后旧 file_id 会立即失效。请返回“上传数据”重新上传 CSV / Excel 文件。',
        suggestReupload: true,
      };
    }
    return base;
  }

  return {
    code: code || 'UNKNOWN_ERROR',
    title: '请求处理失败',
    badge: '未知错误',
    severity: 'danger',
    isRefuse: false,
    retryable: true,
    guidance: '收到未归类的错误响应，系统未展示查询结果。请核对输入并稍后重试。',
  };
}
