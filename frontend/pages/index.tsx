/**
 * pages/index.tsx — Root redirect.
 */
import { useEffect } from "react";
import { useRouter } from "next/router";
import Cookies from "js-cookie";
import { Spinner } from "@/components/ui";

export default function Root() {
  const router = useRouter();
  useEffect(() => {
    const token = Cookies.get("access_token");
    router.replace(token ? "/dashboard" : "/login");
  }, [router]);
  return (
    <div className="flex items-center justify-center min-h-screen bg-surface">
      <Spinner size={32} />
    </div>
  );
}
