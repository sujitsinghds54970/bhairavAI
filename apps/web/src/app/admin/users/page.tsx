"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { Copy, Plus, RefreshCw, Trash2, Users } from "lucide-react";
import { useRouter } from "next/navigation";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  fetchCurrentUser,
  fetchManagedUsers,
  createTenant,
  inviteUser,
  revokeManagedUserAccess,
  selectTenant,
  updateManagedUserRole,
} from "@/lib/api";
import type {
  CurrentUser,
  InvitedUserCredentials,
  ManagedUser,
  UserRole,
} from "@/lib/types";

const inviteRoles: Exclude<UserRole, "OWNER">[] = [
  "ADMIN",
  "MANAGER",
  "MEMBER",
  "VIEWER",
];

export default function AdminUsersPage(): React.JSX.Element {
  const router = useRouter();
  const [user, setUser] = useState<CurrentUser | null>(null);
  const [users, setUsers] = useState<ManagedUser[]>([]);
  const [tenantId, setTenantId] = useState("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Exclude<UserRole, "OWNER">>("MEMBER");
  const [showInvite, setShowInvite] = useState(false);
  const [showCreateTenant, setShowCreateTenant] = useState(false);
  const [tenantName, setTenantName] = useState("");
  const [tenantDomain, setTenantDomain] = useState("");
  const [credentials, setCredentials] = useState<InvitedUserCredentials | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [busyUserId, setBusyUserId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async (): Promise<void> => {
    setError(null);
    try {
      const currentUser = await fetchCurrentUser();
      if (currentUser.role !== "OWNER" && currentUser.role !== "ADMIN") {
        router.replace("/");
        return;
      }
      setUser(currentUser);
      const savedTenant = window.sessionStorage.getItem("bhairav.activeTenant");
      const selectedTenant = currentUser.tenants.some((tenant) => tenant.id === savedTenant)
        ? savedTenant ?? ""
        : currentUser.tenants[0]?.id ?? "";
      setTenantId(selectedTenant);
      if (selectedTenant) {
        window.sessionStorage.setItem("bhairav.activeTenant", selectedTenant);
      }
      setUsers(await fetchManagedUsers());
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not load tenant users.");
    } finally {
      setLoading(false);
    }
  }, [router]);

  useEffect(() => {
    const handleTenantChange = (): void => {
      void refresh();
    };
    void refresh();
    window.addEventListener("tenant-changed", handleTenantChange);
    return () => window.removeEventListener("tenant-changed", handleTenantChange);
  }, [refresh]);

  async function submitInvite(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    if (!tenantId) {
      setError("Select a tenant before inviting a user.");
      return;
    }
    setBusy(true);
    setError(null);
    setCredentials(null);
    try {
      const currentTenantId = window.sessionStorage.getItem("bhairav.activeTenant");
      if (currentTenantId !== tenantId) {
        await selectTenant(tenantId);
        window.sessionStorage.setItem("bhairav.activeTenant", tenantId);
        window.dispatchEvent(new Event("tenant-changed"));
      }
      const invited = await inviteUser({ email, role, tenant_id: tenantId });
      setCredentials(invited);
      setEmail("");
      await refresh();
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not invite user.");
    } finally {
      setBusy(false);
    }
  }

  async function copyCredentials(): Promise<void> {
    if (!credentials) return;
    await navigator.clipboard.writeText(
      `Email: ${credentials.email}\nTemporary password: ${credentials.temporary_password}`,
    );
  }

  async function changeUserRole(
    targetUserId: string,
    nextRole: Exclude<UserRole, "OWNER">,
  ): Promise<void> {
    setBusyUserId(targetUserId);
    setError(null);
    try {
      await updateManagedUserRole(targetUserId, nextRole);
      await refresh();
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not update the user's role.");
    } finally {
      setBusyUserId(null);
    }
  }

  async function revokeUser(targetUser: ManagedUser): Promise<void> {
    if (!window.confirm(`Revoke ${targetUser.email ?? targetUser.full_name}'s access to this tenant?`)) return;
    setBusyUserId(targetUser.id);
    setError(null);
    try {
      await revokeManagedUserAccess(targetUser.id);
      await refresh();
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not revoke tenant access.");
    } finally {
      setBusyUserId(null);
    }
  }

  async function submitTenant(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const tenant = await createTenant(tenantName, tenantDomain);
      await selectTenant(tenant.id);
      setTenantName("");
      setTenantDomain("");
      setShowCreateTenant(false);
      setTenantId(tenant.id);
      window.sessionStorage.setItem("bhairav.activeTenant", tenant.id);
      window.dispatchEvent(new Event("tenant-changed"));
      await refresh();
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Could not create tenant.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="mb-2 text-xs font-semibold uppercase tracking-[0.18em] text-teal-300">
            Tenant administration
          </p>
          <h1 className="text-3xl font-semibold tracking-tight">Tenant users</h1>
          <p className="mt-2 text-sm text-muted-foreground">
            Invite delegated users and review their tenant-specific roles.
          </p>
        </div>
        <div className="flex gap-2">
          <Button variant="outline" size="sm" onClick={() => void refresh()} disabled={loading}>
            <RefreshCw size={14} className={loading ? "animate-spin" : ""} /> Refresh
          </Button>
          {user?.role === "OWNER" && (
            <Button variant="outline" size="sm" onClick={() => setShowCreateTenant(true)}>
              <Plus size={15} /> Create tenant
            </Button>
          )}
          <Button size="sm" onClick={() => setShowInvite(true)} disabled={!user?.tenants.length}>
            <Plus size={15} /> Invite user
          </Button>
        </div>
      </header>

      {error && <p role="alert" className="rounded-lg border border-red-500/20 bg-red-500/5 p-3 text-sm text-red-300">{error}</p>}

      {credentials && (
        <Card className="border-teal-400/20">
          <CardHeader>
            <h2 className="font-medium">Share these one-time credentials securely</h2>
          </CardHeader>
          <CardContent className="space-y-3">
            <p className="text-sm"><span className="text-muted-foreground">Email:</span> {credentials.email}</p>
            {credentials.temporary_password ? (
              <>
                <p className="break-all font-mono text-sm">
                  <span className="font-sans text-muted-foreground">Temporary password: </span>
                  {credentials.temporary_password}
                </p>
                <p className="text-xs text-amber-300">This password is shown only in this response. Share it out of band.</p>
                <Button size="sm" variant="outline" onClick={() => void copyCredentials()}>
                  <Copy size={14} /> Copy credentials
                </Button>
              </>
            ) : (
              <p className="text-sm text-muted-foreground">
                This user already has an account. They should use their existing password.
              </p>
            )}
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader className="flex flex-row items-center gap-2">
          <Users size={17} className="text-teal-300" />
          <h2 className="font-medium">Assigned users</h2>
        </CardHeader>
        <CardContent>
          {loading ? (
            <p className="py-8 text-center text-sm text-muted-foreground">Loading users…</p>
          ) : users.length === 0 ? (
            <p className="py-8 text-center text-sm text-muted-foreground">No users are assigned to this tenant.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[760px] text-left text-sm">
                <thead className="border-b border-border text-xs text-muted-foreground">
                  <tr>
                    <th className="py-3 pr-4 font-medium">Name</th>
                    <th className="py-3 pr-4 font-medium">Email</th>
                    <th className="py-3 pr-4 font-medium">Role</th>
                    <th className="py-3 pr-4 font-medium">Tenants</th>
                    <th className="py-3 font-medium">Status</th>
                    <th className="py-3 pl-4 font-medium">Access</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {users.map((assignedUser) => (
                    <tr key={assignedUser.id}>
                      <td className="py-3 pr-4 font-medium">{assignedUser.full_name}</td>
                      <td className="py-3 pr-4 text-muted-foreground">{assignedUser.email ?? "Phone-only account"}</td>
                      <td className="py-3 pr-4">
                        {assignedUser.role === "OWNER" || assignedUser.id === user?.id ? (
                          assignedUser.role
                        ) : (
                          <select
                            aria-label={`Role for ${assignedUser.email ?? assignedUser.full_name}`}
                            value={assignedUser.role}
                            disabled={busyUserId === assignedUser.id}
                            onChange={(event) =>
                              void changeUserRole(
                                assignedUser.id,
                                event.target.value as Exclude<UserRole, "OWNER">,
                              )
                            }
                            className="rounded-md border border-border bg-black/30 px-2 py-1 text-xs"
                          >
                            {inviteRoles.map((item) => (
                              <option key={item} value={item}>{item}</option>
                            ))}
                          </select>
                        )}
                      </td>
                      <td className="py-3 pr-4">{assignedUser.tenants.map((tenant) => tenant.name).join(", ")}</td>
                      <td className="py-3">{assignedUser.is_active ? "Active" : "Inactive"}</td>
                      <td className="py-3 pl-4">
                        {assignedUser.role !== "OWNER" && assignedUser.id !== user?.id && (
                          <Button
                            size="sm"
                            variant="destructive"
                            disabled={busyUserId === assignedUser.id}
                            onClick={() => void revokeUser(assignedUser)}
                          >
                            <Trash2 size={13} /> Revoke
                          </Button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      {showInvite && (
        <div
          className="fixed inset-0 z-30 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setShowInvite(false);
          }}
        >
          <Card className="w-full max-w-md">
            <CardHeader>
              <h2 className="text-lg font-semibold">Invite a tenant user</h2>
            </CardHeader>
            <CardContent>
              <form className="space-y-4" onSubmit={(event) => void submitInvite(event)}>
                <label className="block space-y-2 text-xs text-muted-foreground">
                  Email
                  <Input
                    type="email"
                    autoComplete="email"
                    value={email}
                    onChange={(event) => setEmail(event.target.value)}
                    required
                  />
                </label>
                <label className="block space-y-2 text-xs text-muted-foreground">
                  Tenant
                  <select
                    value={tenantId}
                    onChange={(event) => setTenantId(event.target.value)}
                    className="h-10 w-full rounded-lg border border-border bg-black/20 px-3 text-sm text-foreground"
                    required
                  >
                    {user?.tenants.map((tenant) => (
                      <option key={tenant.id} value={tenant.id}>{tenant.name}</option>
                    ))}
                  </select>
                </label>
                <label className="block space-y-2 text-xs text-muted-foreground">
                  Role
                  <select
                    value={role}
                    onChange={(event) => setRole(event.target.value as Exclude<UserRole, "OWNER">)}
                    className="h-10 w-full rounded-lg border border-border bg-black/20 px-3 text-sm text-foreground"
                  >
                    {inviteRoles.map((item) => <option key={item} value={item}>{item}</option>)}
                  </select>
                </label>
                <div className="flex justify-end gap-2 pt-2">
                  <Button type="button" variant="outline" onClick={() => setShowInvite(false)}>Cancel</Button>
                  <Button type="submit" disabled={busy || !email || !tenantId}>
                    {busy ? "Creating invite…" : "Create invite"}
                  </Button>
                </div>
              </form>
            </CardContent>
          </Card>
        </div>
      )}
      {showCreateTenant && (
        <div
          className="fixed inset-0 z-30 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setShowCreateTenant(false);
          }}
        >
          <Card className="w-full max-w-md">
            <CardHeader>
              <h2 className="text-lg font-semibold">Create a company tenant</h2>
            </CardHeader>
            <CardContent>
              <form className="space-y-4" onSubmit={(event) => void submitTenant(event)}>
                <label className="block space-y-2 text-xs text-muted-foreground">
                  Company name
                  <Input
                    value={tenantName}
                    onChange={(event) => setTenantName(event.target.value)}
                    minLength={2}
                    maxLength={200}
                    required
                  />
                </label>
                <label className="block space-y-2 text-xs text-muted-foreground">
                  Company domain (optional)
                  <Input
                    type="text"
                    value={tenantDomain}
                    onChange={(event) => setTenantDomain(event.target.value)}
                    maxLength={253}
                    placeholder="example.com"
                  />
                </label>
                <p className="text-xs text-muted-foreground">
                  You will be assigned the OWNER role in the new tenant.
                </p>
                <div className="flex justify-end gap-2 pt-2">
                  <Button type="button" variant="outline" onClick={() => setShowCreateTenant(false)}>
                    Cancel
                  </Button>
                  <Button type="submit" disabled={busy || tenantName.trim().length < 2}>
                    {busy ? "Creating…" : "Create tenant"}
                  </Button>
                </div>
              </form>
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}
