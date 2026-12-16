import type { CloudAccountEntry } from '../hooks/useCloudAccounts';

export interface AccountFailure {
  id: number;
  message: string;
}

/**
 * Run one change in each account, one after the other. A failure in one
 * account leaves the others alone; the result says which failed and why.
 */
export async function inEachAccount(
  accounts: CloudAccountEntry[],
  ids: number[],
  change: (accountId: number) => Promise<unknown>,
): Promise<AccountFailure[]> {
  const failed: AccountFailure[] = [];
  for (const id of ids) {
    try {
      await change(id);
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      const label = accounts.find((account) => account.id === id)?.label;
      failed.push({ id, message: accounts.length > 1 && label ? `${label}: ${message}` : message });
    }
  }
  return failed;
}

/** The name Bambu Cloud saves an edited preset under: the one in its settings, if there is one. */
export function savedPresetName(setting: Record<string, unknown>, idKey: string, name: string): string {
  const value = setting[idKey];
  const inSetting = Array.isArray(value) ? value.find(Boolean) : value;
  return inSetting ? String(inSetting).replace(/^"+|"+$/g, '') : name;
}
