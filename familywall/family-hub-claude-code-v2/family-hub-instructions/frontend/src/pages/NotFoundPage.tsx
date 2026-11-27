import { Compass } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Empty } from '@/components/States'

export function NotFoundPage() {
  return (
    <main className="mx-auto max-w-md px-4 py-20">
      <Empty icon={<Compass className="h-10 w-10" />} title="找不到這個頁面">
        <Link to="/" className="text-sm font-medium underline underline-offset-4">回到我的家庭</Link>
      </Empty>
    </main>
  )
}
