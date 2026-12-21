/** Модули консоли с выключателем (#193, ADR-0018). Пока один: «Продажи (CRM)». */
export type ModuleKey = 'crm';

export interface ConsoleModule {
  key: ModuleKey;
  name: string;
  enabled: boolean;
  changedAt: string | null;
  changedBy: { id: string; fullName: string } | null;
}

export type ModuleState = Partial<Record<ModuleKey, boolean>>;
