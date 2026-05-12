import requests
from bs4 import BeautifulSoup
import os
import hashlib
import logging
import time
import random
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading

class NewsScraperNankai:
    def __init__(self):
        self.base_url = "http://news.nankai.edu.cn"
        self.first_page = "https://news.nankai.edu.cn/gynk/index.shtml"
        self.page_template1 = "https://news.nankai.edu.cn/gynk/system/count//0020000/000000000000/000/000/c0020000000000000000_0000000{}.shtml"
        self.max_pages1 = 12

        #self.page_template2 = "https://news.nankai.edu.cn/mtnk/system/count//0006000/000000000000/000/001/c0006000000000000000_00000{}.shtml"
        #self.max_pages2 = 1004
        self.output_dir = "output__光影南开"
        self.snapshot_dir = "snapshots__光影南开"

        os.makedirs(self.output_dir, exist_ok=True)
        os.makedirs(self.snapshot_dir, exist_ok=True)

        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s - %(levelname)s - %(message)s',
            handlers=[
                logging.FileHandler('scraper.log', encoding='utf-8'),
                logging.StreamHandler()
            ]
        )

        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8'
        }

        self.lock = threading.Lock()

    def get_page_urls(self):
        urls = [self.first_page]
        for i in range(1, self.max_pages1):
            page_num = str(i).zfill(2)
            url = self.page_template1.format(page_num)
            urls.append(url)
        # for i in range(1000, self.max_pages2):
        #     page_num = str(i).zfill(4)
        #     url = self.page_template2.format(page_num)
        #     urls.append(url)
        return urls

    def get_soup(self, url, retries=3):
        for i in range(retries):
            try:
                time.sleep(random.uniform(1, 3))
                response = requests.get(url, headers=self.headers, timeout=10)
                response.encoding = 'utf-8'
                if response.status_code == 200:
                    html_content = response.text
                    return BeautifulSoup(html_content, 'html.parser'), html_content
                else:
                    logging.warning(f"Failed to fetch {url}, status code: {response.status_code}")
            except Exception as e:
                logging.error(f"Attempt {i + 1} failed for {url}: {str(e)}")
                if i == retries - 1:
                    logging.error(f"All attempts failed for {url}")
                time.sleep(random.uniform(2, 5))
        return None, None

    def save_snapshot(self, url, html_content):
        try:
            snapshot_hash = hashlib.md5(html_content.encode('utf-8')).hexdigest()
            snapshot_file = os.path.join(self.snapshot_dir, f"{snapshot_hash}.html")
            with open(snapshot_file, "w", encoding="utf-8") as f:
                f.write(html_content)
            logging.info(f"Snapshot saved for {url}: {snapshot_file}")
            return snapshot_hash
        except Exception as e:
            logging.error(f"Error saving snapshot for {url}: {str(e)}")
            return None

    def parse_news_list_page(self, url, page_number):
        soup, html_content = self.get_soup(url)
        if not soup:
            logging.error(f"解析页面失败: {url}")
            return []

        news_items = []
        tables = soup.find_all('table', attrs={'width': "98%", 'border': "0", 'cellpadding': "0", 'cellspacing': "0"})

        for table in tables:
            try:
                title_link = table.find('a')
                if not title_link:
                    continue

                title = title_link.text.strip()
                href = title_link.get('href', '')
                news_url = self.base_url + href if href.startswith('/') else href
                date_td = table.find('td', align="right")
                date = date_td.text.strip() if date_td else None

                logging.info(f"抓取新闻: {title} | 日期: {date} | 链接: {news_url}")

                news_soup, news_html_content = self.get_soup(news_url)
                if news_soup:
                    news_snapshot_hash = self.save_snapshot(news_url, news_html_content)
                    
                    anchor_texts = []
                    for span in news_soup.find_all('span', class_='cms_block_span'):
                        for a in span.find_all('a', href=True)[:2]:  
                            anchor_text = a.text.strip()
                            anchor_texts.append(anchor_text) 
                else:
                    news_snapshot_hash = None
                    anchor_texts = []

                news_items.append({
                    'title': title,
                    'url': news_url,
                    'date': date,
                    'news_snapshot_hash': news_snapshot_hash,
                    'anchor_texts': anchor_texts[:2]  
                })
            except Exception as e:
                logging.error(f"解析新闻条目出错: {str(e)}")

        logging.info(f"新闻条目列表（页面 {page_number}）: {news_items}")

        if news_items:
            output_file = os.path.join(self.output_dir, f"news_page_{page_number}.txt")
            try:
                with open(output_file, "w", encoding="utf-8") as f:
                    for item in news_items:
                        f.write(f"Title: {item['title']}\n")
                        f.write(f"URL: {item['url']}\n")
                        f.write(f"Date: {item['date']}\n")
                        f.write(f"News Snapshot Hash: {item['news_snapshot_hash']}\n")
                        f.write("Anchor Texts:\n")
                        f.write(str(item['anchor_texts']) + "\n")  
                        f.write("-" * 80 + "\n")
                logging.info(f"成功生成输出文件: {output_file}")
            except Exception as e:
                logging.error(f"写入输出文件出错: {str(e)}")
        else:
            logging.warning(f"新闻条目列表为空，不生成输出文件")

        return news_items

    def scrape_page(self, url, page_number):
        return self.parse_news_list_page(url, page_number)

    def run(self):
        urls = self.get_page_urls()

        with ThreadPoolExecutor(max_workers=10) as executor:
            futures = [executor.submit(self.scrape_page, url, i + 1) for i, url in enumerate(urls)]

            for future in as_completed(futures):
                try:
                    news_items = future.result()
                    logging.info(f"完成页面抓取，页面编号: {len(news_items)} 条新闻")
                except Exception as e:
                    logging.error(f"线程执行出错: {e}")

        logging.info(f"抓取完毕")          
   # modified spider.py

if __name__ == "__main__":
    scraper = NewsScraperNankai()
    scraper.run()