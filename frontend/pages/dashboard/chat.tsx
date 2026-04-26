/**
 * pages/dashboard/chat.tsx
 * Full-page AI financial assistant chat interface.
 */
import React from "react";
import DashboardLayout from "@/components/layout/DashboardLayout";
import ChatWindow from "@/components/chat/ChatWindow";

export default function ChatPage() {
  return (
    <DashboardLayout>
      {/* Page fills all available vertical space */}
      <div className="flex flex-col h-[calc(100vh-5rem)] max-h-[900px] min-h-[500px]">
        <ChatWindow className="flex-1 min-h-0" />
      </div>
    </DashboardLayout>
  );
}
