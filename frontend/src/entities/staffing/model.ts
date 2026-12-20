/** Сотрудник в закреплениях и замещениях: id и ФИО (ADR-0002, #128). */
export interface Person {
  id: string;
  fullName: string;
}

/** Компания с текущим аккаунт-менеджером (GET /api/v1/assignments/); у свободной — null. */
export interface CompanyAssignment {
  companyId: string;
  name: string;
  inn: string | null;
  operator: Person | null;
  since: string | null;
}

export interface AssignRequest {
  company: string;
  operator: string;
}

/** Итог закрепления или передачи: сколько открытых обращений перешло новому АМ. */
export interface AssignResult {
  companyId: string;
  operator: Person;
  movedTickets: number;
}
