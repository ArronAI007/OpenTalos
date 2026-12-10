import { permanentRedirect } from "next/navigation";

export default function AgentRLEvalsPage() {
  permanentRedirect("/eval?scope=agentrl");
}
