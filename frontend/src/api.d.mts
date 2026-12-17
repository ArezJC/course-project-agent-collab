export type UserRole = "ADMIN" | "TEACHER" | "STUDENT";
export type ProjectRole = "TEACHER" | "LEADER" | "MEMBER";
export interface User { id: number; username: string; display_name: string; role: UserRole; csrf_token: string }
export interface Course { id: number; course_code: string; course_name: string; semester: string; can_create_project: boolean }
export interface Project { id: number; course_id: number; title: string; current_stage: string; my_role?: ProjectRole | null }
export interface ProjectDetail extends Project { raw_requirement: string; stage_version: number; srs_locked: boolean }
export interface NewProject { course_id: number; title: string; raw_requirement: string }
export class ApiError extends Error {
  constructor(status: number, code: string, requestId?: string);
  status: number;
  code: string;
  requestId: string;
}
export const api: {
  login(username: string, password: string): Promise<User>;
  me(): Promise<User>;
  logout(csrf: string): Promise<void>;
  courses(): Promise<Course[]>;
  projects(): Promise<Project[]>;
  project(id: number): Promise<ProjectDetail>;
  create(body: NewProject, csrf: string, idempotencyKey: string): Promise<ProjectDetail>;
};
export function createIdempotency(newKey: () => string): { keyFor(body: NewProject): string; complete(body: NewProject): void; clear(): void };
