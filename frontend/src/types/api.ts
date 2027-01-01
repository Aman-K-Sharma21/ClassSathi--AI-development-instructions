export type UUID = string;
export type ISODateTime = string;
export type ISODate = string;

export interface ApiSuccessResponse<T> {
  data: T;
}

export interface ValidationErrorDetail {
  field: string;
  message: string;
  type?: string;
}

export interface ApiErrorPayload {
  code: string;
  message: string;
  details?: unknown;
  request_id?: string;
}

export interface ApiErrorResponse {
  error: ApiErrorPayload;
}

export interface PaginationMeta {
  limit: number;
  offset: number;
  total: number;
}

export interface PaginatedData<T> {
  items: T[];
  pagination: PaginationMeta;
}

export interface AuthUser {
  id: UUID;
  email: string;
  display_name: string;
  timezone: string;
}

export interface UserProfile extends AuthUser {
  created_at: ISODateTime;
}

export interface LoginRequest {
  email: string;
  password: string;
}

export interface RegisterRequest {
  email: string;
  password: string;
  display_name: string;
  timezone?: string;
}

export interface AuthSessionData {
  user: AuthUser;
  access_token: string;
  token_type: 'bearer';
  expires_in: number;
  csrf_token: string;
}

export interface RefreshData {
  access_token: string;
  token_type: 'bearer';
  expires_in: number;
  csrf_token: string;
}
