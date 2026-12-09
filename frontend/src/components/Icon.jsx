import { SvgIcon } from '@mui/material';
import {
  ArrowRight, Bell, Download, Maximize2, Minus, RotateCw, BarChart3, ChevronDown, ChevronLeft, ChevronRight, CircleAlert, CircleCheck, CircleX, Clock, Info,
  FileSearch, FileStack, FileText, Gauge, History, Inbox, LayoutDashboard, ListChecks, LogOut, Menu,
  MessageSquareText, MoreHorizontal, Percent, Plus, ScrollText, Search, Settings, ShieldCheck,
  SlidersHorizontal, Timer, TrendingUp, Users, X,
} from 'lucide-react';

// Stable semantic names used across the app. Add new names here rather than
// importing lucide icons directly, so the icon set stays consistent.
const icons = {
  dashboard: LayoutDashboard,
  users: Users,
  requests: FileText,
  shield: ShieldCheck,
  search: Search,
  plus: Plus,
  menu: Menu,
  close: X,
  left: ChevronLeft,
  right: ChevronRight,
  down: ChevronDown,
  more: MoreHorizontal,
  clock: Clock,
  check: CircleCheck,
  reject: CircleX,
  review: MessageSquareText,
  inbox: Inbox,
  logout: LogOut,
  filter: SlidersHorizontal,
  arrow: ArrowRight,
  bell: Bell,
  queue: ListChecks,
  documents: FileStack,
  verify: FileSearch,
  reports: BarChart3,
  audit: ScrollText,
  settings: Settings,
  timer: Timer,
  percent: Percent,
  trend: TrendingUp,
  gauge: Gauge,
  history: History,
  download: Download,
  minus: Minus,
  fit: Maximize2,
  rotate: RotateCw,
  info: Info,
  alert: CircleAlert,
};

export default function Icon({ name, sx, ...props }) {
  const component = icons[name] || icons.requests;
  return <SvgIcon component={component} inheritViewBox {...props} aria-hidden="true"
    sx={{ fill: 'none', stroke: 'currentColor', strokeWidth: 1.8, ...sx }} />;
}
