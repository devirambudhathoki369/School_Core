import {
    ArchiveBoxArrowDownIcon, ArchiveBoxIcon, ArrowPathIcon, ArrowsPointingInIcon, ArrowsRightLeftIcon, ClipboardDocumentListIcon,
    CodeBracketIcon, DevicePhoneMobileIcon, DocumentMagnifyingGlassIcon, DocumentTextIcon, EyeSlashIcon, GlobeAltIcon, HashtagIcon, LanguageIcon,
    ListBulletIcon, LockClosedIcon, LockOpenIcon, PencilIcon, PencilSquareIcon, PhotoIcon, PresentationChartBarIcon, QueueListIcon, ScissorsIcon,
    Square3Stack3DIcon, Squares2X2Icon, TableCellsIcon, ViewfinderCircleIcon, WrenchScrewdriverIcon,
} from "@heroicons/react/24/outline";

// One outline glyph for each tool, all in the brand's ink.
export const ICONS = {
    merge: ArrowsPointingInIcon, split: ScissorsIcon, organize: Squares2X2Icon, rotate: ArrowPathIcon, crop: ViewfinderCircleIcon, page_numbers: HashtagIcon,
    compress: ArchiveBoxArrowDownIcon, repair: WrenchScrewdriverIcon, ocr: DocumentMagnifyingGlassIcon, pdfa: ArchiveBoxIcon,
    word_to_pdf: DocumentTextIcon, powerpoint_to_pdf: PresentationChartBarIcon, excel_to_pdf: TableCellsIcon, jpg_to_pdf: PhotoIcon, html_to_pdf: GlobeAltIcon, scan_to_pdf: DevicePhoneMobileIcon,
    pdf_to_word: DocumentTextIcon, pdf_to_powerpoint: PresentationChartBarIcon, pdf_to_excel: TableCellsIcon, pdf_to_jpg: PhotoIcon, pdf_to_markdown: CodeBracketIcon,
    edit: PencilSquareIcon, sign: PencilIcon, watermark: Square3Stack3DIcon, form_fill: ClipboardDocumentListIcon,
    protect: LockClosedIcon, unlock: LockOpenIcon, redact: EyeSlashIcon, compare: ArrowsRightLeftIcon, summarize: ListBulletIcon, translate: LanguageIcon, workflow: QueueListIcon,
};
export const iconOf = (code) => ICONS[code] || DocumentTextIcon;

// What goes in and what comes out, said on the conversion boxes.
export const FROM_TO = {
    word_to_pdf: ["DOCX", "PDF"], powerpoint_to_pdf: ["PPTX", "PDF"], excel_to_pdf: ["XLSX", "PDF"], jpg_to_pdf: ["JPG", "PDF"], html_to_pdf: ["HTML", "PDF"], scan_to_pdf: ["PHOTO", "PDF"],
    pdf_to_word: ["PDF", "DOCX"], pdf_to_powerpoint: ["PDF", "PPTX"], pdf_to_excel: ["PDF", "XLSX"], pdf_to_jpg: ["PDF", "JPG"], pdf_to_markdown: ["PDF", "MD"], pdfa: ["PDF", "PDF/A"],
};
