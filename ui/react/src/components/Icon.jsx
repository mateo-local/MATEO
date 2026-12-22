/**
 * Iconos de la biblioteca Lucide (`lucide-react`, licencia ISC).
 *
 * Antes cada icono era un trazo SVG escrito a mano en este archivo: se veían
 * parecidos, pero no eran iconos de ninguna biblioteca y cada trazo nuevo era
 * un dibujo improvisado. Ahora todos salen de Lucide, el juego de iconos de
 * línea estándar (viewBox 24, sin relleno, extremos redondeados), igual que
 * usan las interfaces de escritorio actuales. La API no cambia: `name` es
 * el nombre corto que ya usaban los componentes y la demo.
 */
import {
  ArrowUp,
  BookOpen,
  Brain,
  Check,
  ChevronDown,
  CircleHelp,
  Code,
  Copy,
  Cpu,
  Download,
  Folder,
  Gauge,
  Image,
  Languages,
  Lightbulb,
  MessageSquare,
  Mic,
  PanelLeft,
  Paperclip,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  Settings,
  Shield,
  Sparkles,
  Square,
  Star,
  Moon,
  Trash2,
  Upload,
  Wrench,
  X,
} from 'lucide-react';

const ICONOS = {
  chat: MessageSquare,
  code: Code,
  cpu: Cpu,
  gear: Settings,
  trash: Trash2,
  plus: Plus,
  search: Search,
  moon: Moon,
  star: Star,
  download: Download,
  upload: Upload,
  folder: Folder,
  check: Check,
  x: X,
  up: ArrowUp,
  stop: Square,
  edit: Pencil,
  copy: Copy,
  refresh: RefreshCw,
  spark: Sparkles,
  chevron: ChevronDown,
  paperclip: Paperclip,
  book: BookOpen,
  shield: Shield,
  mic: Mic,
  image: Image,
  // [1.7.52] Herramientas y Memoria.
  wrench: Wrench,
  languages: Languages,
  bulb: Lightbulb,
  brain: Brain,
  // [1.7.53] Botón del menú lateral escondido.
  panel: PanelLeft,
  // [1.7.66] Ayuda local y prueba de velocidad.
  help: CircleHelp,
  gauge: Gauge,
};

export function Icon({ name, size = 17, stroke = 1.6, ...resto }) {
  const Componente = ICONOS[name];
  if (!Componente) return null;
  return (
    <Componente
      size={size}
      strokeWidth={stroke}
      aria-hidden="true"
      focusable="false"
      {...resto}
    />
  );
}
