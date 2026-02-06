"""Type definitions"""

export interface Session {
  id: string;
  userId: string;
  createdAt: string;
}

export interface User {
  id: string;
  email: string;
  name: string;
}
