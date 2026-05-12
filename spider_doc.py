import requests
from bs4 import BeautifulSoup
import os
import time
from urllib.parse import urljoin, urlparse
from collections import deque
import re
import uuid


SAVE_PATH = "output"
if not os.path.exists(SAVE_PATH):
    os.makedirs(SAVE_PATH)

START_URL = 'https://www.nankai.edu.cn'

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36'
}

MAX_PAGES = 10000
BATCH_SIZE = 3000
DELAY = 1
MAX_DOCS = 200  

ATTACHMENT_PATTERN = re.compile(r'.*\.(pdf|docx?|xlsx?|pptx?|zip|rar)$', re.IGNORECASE)

def parse_robots(url):
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    try:
        response = requests.get(robots_url, headers=HEADERS, timeout=10)
        if response.status_code == 200:
            disallow = []
            for line in response.text.split('\n'):
                if line.strip().lower().startswith('disallow'):
                    parts = line.split(':', 1)
                    if len(parts) == 2:
                        disallow.append(parts[1].strip())
            return disallow
    except Exception as e:
        print(f"无法获取robots.txt: {e}")
    return []

def is_allowed(url, disallow_list):
    parsed = urlparse(url)
    path = parsed.path
    for rule in disallow_list:
        if rule == '':
            continue
        if path.startswith(rule):
            return False
    return True

def extract_links_and_attachments(soup, base_url, domain):
    links = set()
    attachments = []
    for a_tag in soup.find_all('a', href=True):
        href = a_tag['href'].strip()
        full_url = urljoin(base_url, href)
        if urlparse(full_url).netloc.endswith(domain):
            full_url = full_url.split('#')[0]
            if re.match(r'^https?://', full_url):
                if ATTACHMENT_PATTERN.match(full_url):
                    attachments.append((full_url, a_tag.get_text(strip=True)))
                else:
                    links.add(full_url)
    return links, attachments

def extract_page_info(url, soup, attachments, downloaded_files):
    date = ''
    date_classes = [
        'news-date', 'arti_update', 'date', 'time', 'publish-date', 'pubtime',
        'post-meta__date', 'post-date', 'article-date', 'release-time'
    ]
    for tag in soup.find_all(['span', 'div', 'p', 'time']):
        if tag.has_attr('class'):
            if any(cls in date_classes for cls in tag['class']):
                date = tag.get_text(strip=True)
                m = re.search(r'(\d{4}-\d{2}-\d{2})', date)
                if m:
                    date = m.group(1)
                break

    if not date:
        text = soup.get_text()
        m = re.search(r'(上传时间|发布时间|日期|时间)[^\d]*(\d{4}-\d{2}-\d{2})', text)
        if m:
            date = m.group(2)

    
    page_infos = []
    for attach_url, attach_title in attachments:
        if attach_url in downloaded_files:
            continue  
        doc_type = attach_url.split('.')[-1].lower()
        filename = f"{uuid.uuid4()}.{doc_type}"
        file_save_path = os.path.join(SAVE_PATH, filename)
      
        try:
            resp = requests.get(attach_url, headers=HEADERS, timeout=20)
            if resp.status_code == 200:
                with open(file_save_path, 'wb') as f:
                    f.write(resp.content)
                downloaded_files.add(attach_url)
                page_infos.append({
                    'title': attach_title if attach_title else filename,
                    'url': attach_url,
                    'type': doc_type,
                    'date': date,
                    'filename': filename
                })
        except Exception as e:
            print(f"下载附件失败: {attach_url}，原因: {e}")
    return page_infos

def save_txt(data_buffer, file_index):
    file_path = os.path.join(SAVE_PATH, f'data_{file_index}.txt')
    with open(file_path, 'w', encoding='utf-8') as f:
        for item in data_buffer:
            f.write(f"Title: {item['title']}\n")
            f.write(f"URL: {item['url']}\n")
            f.write(f"Type: {item['type']}\n")
            f.write(f"Date: {item['date']}\n")
            f.write(f"Filename: {item['filename']}\n")
            f.write('-' * 80 + '\n')
    print(f"保存 {len(data_buffer)} 个文档到 {file_path}")

def main():
    parsed_start = urlparse(START_URL)
    domain = parsed_start.netloc

    disallow_list = parse_robots(START_URL)
    if not is_allowed(START_URL, disallow_list):
        print(f"起始URL {START_URL} 被robots.txt禁止爬取。")
        return

    queue = deque([START_URL])
    visited = set()
    data_buffer = []
    file_index = 1
    doc_count = 0
    downloaded_files = set()

    while queue and doc_count < MAX_PAGES:
        if doc_count >= MAX_DOCS:
            print(f"已下载{MAX_DOCS}个文档，任务结束。")
            break

        current_url = queue.popleft()
        if current_url in visited:
            continue
        if not is_allowed(current_url, disallow_list):
            print(f"跳过被robots.txt禁止的URL: {current_url}")
            continue

        try:
            response = requests.get(current_url, headers=HEADERS, timeout=10)
            if response.status_code != 200:
                print(f"无法访问URL: {current_url} 状态码: {response.status_code}")
                continue

            soup = BeautifulSoup(response.content, 'html.parser')
            outlinks, attachments = extract_links_and_attachments(soup, current_url, domain)

            if len(attachments) == 0:
                visited.add(current_url)
                for link in outlinks:
                    if link not in visited:
                        queue.append(link)
                continue

            page_infos = extract_page_info(current_url, soup, attachments, downloaded_files)
            if not page_infos:
                visited.add(current_url)
                for link in outlinks:
                    if link not in visited:
                        queue.append(link)
                continue

            data_buffer.extend(page_infos)
            doc_count += len(page_infos)
            print(f"爬取文档 {doc_count}: {current_url}")

            if doc_count >= MAX_DOCS:
                print(f"已下载{MAX_DOCS}个文档，任务结束。")
                break

            if doc_count >= BATCH_SIZE:
                save_txt(data_buffer, file_index)
                data_buffer = []
                file_index += 1

            for link in outlinks:
                if link not in visited:
                    queue.append(link)

            visited.add(current_url)
            time.sleep(DELAY)

        except Exception as e:
            print(f"处理URL {current_url} 时出错: {e}")
            continue

    if data_buffer:
        save_txt(data_buffer, file_index)

    print("爬取完成。")

if __name__ == '__main__':
    main()