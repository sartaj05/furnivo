export type RoleNavigationItem = {
  key: string
  label: string
  description: string
}

const COMMON: RoleNavigationItem = {
  key: 'dashboard',
  label: 'Dashboard',
  description: 'Review the current workspace activity and next actions.',
}

const NAVIGATION: Record<string, RoleNavigationItem[]> = {
  admin: [
    COMMON,
    { key: 'workspace', label: 'Workspace', description: 'Manage the active workspace and team access.' },
    { key: 'operations', label: 'Operations', description: 'Review backups, health, and operational controls.' },
  ],
  sales: [
    COMMON,
    { key: 'quotes', label: 'Quotes', description: 'Create and follow up on customer quotations.' },
    { key: 'customers', label: 'Customers', description: 'Manage customer records and conversations.' },
  ],
  designer: [
    COMMON,
    { key: 'quotes', label: 'Quotes', description: 'Prepare customer quotes and design configurations.' },
    { key: 'production', label: 'Production', description: 'Follow designs moving into production.' },
  ],
  workshop_operator: [
    COMMON,
    { key: 'workshop', label: 'Workshop', description: 'Review assigned work and capture production updates.' },
    { key: 'production', label: 'Production', description: 'Track production tasks and quality checkpoints.' },
  ],
  installer: [
    COMMON,
    { key: 'field', label: 'Field jobs', description: 'Review assigned installations and field updates.' },
  ],
  accountant: [
    COMMON,
    { key: 'invoices', label: 'Invoices', description: 'Review invoices, balances, and payment status.' },
    { key: 'payments', label: 'Payments', description: 'Review payment records and reconciliation.' },
  ],
  client: [
    COMMON,
    { key: 'quotes', label: 'Quotes', description: 'Review quotes and approval requests.' },
    { key: 'service', label: 'Service', description: 'Follow service requests and project support.' },
  ],
}

export function getRoleNavigation(role?: string): RoleNavigationItem[] {
  const normalizedRole = String(role || 'client').toLowerCase()
  return NAVIGATION[normalizedRole] || [COMMON]
}
