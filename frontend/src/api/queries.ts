import {
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
  type UseMutationOptions,
} from "@tanstack/react-query";
import { api } from "./client";
import type { AppSettings, ProjectDetail, ProjectStatus, ProjectSummary } from "./types";

/** Query keys. Everything project-scoped lives under ["project", id] so one invalidation covers it. */
export const keys = {
  projects: ["projects"] as const,
  project: (id: number) => ["project", id] as const,
  status: (id: number) => ["project", id, "status"] as const,
  settings: ["settings"] as const,
};

export function useProjects() {
  return useQuery({ queryKey: keys.projects, queryFn: () => api<ProjectSummary[]>("/api/projects") });
}

export function useProject(id: number | undefined) {
  return useQuery({
    queryKey: keys.project(id ?? -1),
    queryFn: () => api<ProjectDetail>(`/api/projects/${id}`),
    enabled: id !== undefined && Number.isFinite(id),
  });
}

export function useProjectStatus(id: number) {
  return useQuery({
    queryKey: keys.status(id),
    queryFn: () => api<ProjectStatus>(`/api/projects/${id}/status`),
  });
}

export function useAppSettings() {
  return useQuery({ queryKey: keys.settings, queryFn: () => api<AppSettings>("/api/settings") });
}

/**
 * Central invalidation after any mutation: the project's data (including /status, which the
 * stepper renders) and the project list (updated_at changes). Pass no id to refresh everything.
 */
export function invalidateAfterMutation(qc: QueryClient, projectId?: number) {
  if (projectId === undefined) return qc.invalidateQueries();
  return Promise.all([
    qc.invalidateQueries({ queryKey: keys.project(projectId) }),
    qc.invalidateQueries({ queryKey: keys.projects }),
  ]);
}

/**
 * useMutation that always refreshes the project's status afterwards (success or failure: a failed
 * run changes status too). Step components use this for every write.
 */
export function useProjectMutation<TData = unknown, TVars = void, TErr = Error>(
  projectId: number | undefined,
  options: UseMutationOptions<TData, TErr, TVars>,
) {
  const qc = useQueryClient();
  return useMutation<TData, TErr, TVars>({
    ...options,
    onSettled: async (...args) => {
      await invalidateAfterMutation(qc, projectId);
      return options.onSettled?.(...args);
    },
  });
}
