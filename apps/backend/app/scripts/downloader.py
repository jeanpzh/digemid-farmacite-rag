from scrapy.crawler import CrawlerProcess

from app.configs.scrapy_digemid import DIGEMID_SETTINGS, DigemidPdfSpider


def bulk_download_pdfs() -> None:
    """Download DIGEMID PDFs through the configured Scrapy pipeline."""
    process = CrawlerProcess(DIGEMID_SETTINGS)
    process.crawl(DigemidPdfSpider)
    process.start()
