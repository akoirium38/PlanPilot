// Supabase implementation of ChatSource. RLS decides what each query returns.

import { createSupabaseBrowserClient } from "@/lib/supabase/client";
import type { MemberRole } from "@/lib/plan/types";
import type { ChatMessage, ChatSource } from "./history";

// Throws on a Supabase error so loadHistoryPage reports it as a load error.
function check<T>(result: { data: unknown; error: { message: string } | null }): T | null {
  if (result.error) throw new Error(result.error.message);
  return result.data as T | null;
}

export function createSupabaseChatSource(): ChatSource {
  const supabase = createSupabaseBrowserClient();

  return {
    async currentUserId() {
      const { data, error } = await supabase.auth.getUser();
      if (error) throw new Error(error.message);
      return data.user?.id ?? null;
    },

    async viewerRole(projectId) {
      const { data: auth, error: authError } = await supabase.auth.getUser();
      if (authError) throw new Error(authError.message);
      const userId = auth.user?.id;
      if (!userId) return null;

      const result = await supabase
        .from("project_members")
        .select("role")
        .eq("project_id", projectId)
        .eq("user_id", userId)
        .maybeSingle();
      const row = check<{ role: MemberRole }>(result);
      return row?.role ?? null;
    },

    async messages(projectId, before, limit) {
      let query = supabase
        .from("chat_messages")
        .select("id, role, author_id, content, tool_calls, created_at")
        .eq("project_id", projectId)
        .order("created_at", { ascending: false })
        .limit(limit);
      if (before) query = query.lt("created_at", before);
      const result = await query;
      return check<ChatMessage[]>(result) ?? [];
    },
  };
}
