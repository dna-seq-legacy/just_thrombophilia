from oakvar import BasePostAggregator
from pathlib import Path
import sys
cur_path = str(Path(__file__).parent)
sys.path.append(cur_path)
import sqlite3
import thrombophilia_ref_homo
import requests
import csv
import json

MODULE_NAME = "thrombophilia"

class CravatPostAggregator (BasePostAggregator):
    sql_insert:str = """ INSERT INTO thrombophilia (
                        rsid,
                        gene,
                        risk_allele,
                        genotype,
                        conclusion,
                        genotype_conclusion,
                        weight,
                        pmid,
                        population,
                        studydesign,
                        pvalue,
                        weightcolor
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?) """
    ref_homo:thrombophilia_ref_homo.ThrombophiliaRefHomo = thrombophilia_ref_homo.ThrombophiliaRefHomo()

    def check(self):
        return True

    def setup (self):
        self.ref_homo.init(self, self.sql_insert)
        modules_path:str = str(Path(__file__).parent)
        sql_file:str = modules_path + "/data/thrombophilia.sqlite"
        if Path(sql_file).exists():
            self.thrombophilia_conn:sqlite3.Connection = sqlite3.connect(sql_file)
            self.thrombophilia_cursor:sqlite3.Cursor = self.thrombophilia_conn.cursor()

        self.result_path:Path = Path(self.output_dir, self.run_name + "_longevity.sqlite")
        self.longevity_conn:sqlite3.Connection = sqlite3.connect(self.result_path)
        self.longevity_cursor:sqlite3.Cursor = self.longevity_conn.cursor()
        sql_create:str = """ CREATE TABLE IF NOT EXISTS thrombophilia (
            id integer NOT NULL PRIMARY KEY,
            rsid text,
            gene text,
            risk_allele text,
            genotype text,
            conclusion text,
            genotype_conclusion text,
            weight float,
            pmid text,
            population text,
            studydesign text,
            pvalue text,
            weightcolor text
            )"""
        self.longevity_cursor.execute(sql_create)
        self.longevity_conn.commit()
        self.longevity_cursor.execute("DELETE FROM thrombophilia;")
        self.ref_homo.setup()

        self.json_path = Path(self.output_dir, "output.json")
        if self.json_path.is_file():
            pass
        else:
            with open(self.json_path, "w") as json:
                json.write("[{}]")


    def cleanup (self):
        self.create_tsv_for_llm(MODULE_NAME)
        self.write_json_with_llm_response(MODULE_NAME)
        if self.longevity_cursor is not None:
            self.longevity_cursor.close()
        if self.longevity_conn is not None:
            self.longevity_conn.commit()
            self.longevity_conn.close()
        if self.thrombophilia_cursor is not None:
            self.thrombophilia_cursor.close()
        if self.thrombophilia_conn is not None:
            self.thrombophilia_conn.close()
        return


    def get_color(self, w, scale = 1.5):
        w = float(w)
        if w < 0:
            w = w * -1
            w = 1 - w * scale
            if w < 0:
                w = 0
            color = format(int(w * 255), 'x')
            if len(color) == 1:
                color = "0" + color
            color = "ff" + color + color
        else:
            w = 1 - w * scale
            if w < 0:
                w = 0
            color = format(int(w * 255), 'x')
            if len(color) == 1:
                color = "0" + color
            color = color + "ff" + color

        return color
    
    def merge_studies(self, studies):
        studydesign = ''
        for study in studies:
            pmid = '<p>[PMID: ' + str(study[0]) + ']: '
            studydesign += pmid + str(study[1]) + ' (p-value: ' + str(study[2]) + '). </p>'
        return studydesign


    def create_tsv_for_llm(self, module_name):
        tsv_path = Path(self.output_dir, module_name + ".tsv")
        cursor_to_sqlite = self.longevity_cursor
        cursor_to_sqlite.execute(f"SELECT * FROM {module_name}")
        column_names = list(map(lambda x: x[0], cursor_to_sqlite.description))
        rows = cursor_to_sqlite.fetchall()

        with open(tsv_path, 'w', encoding="utf-8") as tsv_file:
            writer = csv.writer(tsv_file, delimiter='\t')
            writer.writerow(column_names)
            for row in rows:
                writer.writerow(list(row))
        return


    def write_json_with_llm_response(self, module_name):
        json_path = self.json_path
        tsv_path = Path(self.output_dir, module_name + ".tsv")

        url = "http://agingkills.eu:8088/v1/chat/completions"

        prompt = """
                    You will be provided a piece of personalized genomic report of some person.
                    You have to analyze information and based on it provide recommendations that can be made based on the information.
                    This recommendations should contain the following information:
                    Identification of Crucial Genotypes: Highlighting specific genotypes that are significant for the individual's health,
                    such as those related to common genetic disorders, responses to medications, or predispositions to certain conditions.
                    Devide those Crucial Genotypes into two groups: 'Beneficial Genotypes' and 'Detrimental Genotypes'.
                    Interactions Between Genotypes: Analyzing how different genotypes might interact with each other, either amplifying or
                    mitigating risks. For example, some genetic variants might work together to increase the risk of a particular disease.
                    Risk Assessment: Providing information on the risks associated with certain genotypes, such as the likelihood of
                    developing specific diseases or conditions, always devide those risks into two groups: longevity related risks and general risks.
                    Risk Reduction Strategies: Offering recommendations for lifestyle changes,
                    dietary adjustments, or medical interventions that could help mitigate the risks associated with certain genetic profiles.
                    Additional Insights: Any other relevant information that could be
                    useful for the individual based on their genomic profile.
                    Always make information clear, talk only about genes and genotypes that were provided to you, It should be clear, that you provide
                    the summarization of the information of the genotypes and genes that were provided to you in the report.
                    In your answer do not write the header of the whole text, for example, do not write "Personalized Genomic Report Analysis".
                    Do not ask follow-up questions. Do not ask if the user understood the provided information or not.
                    Also you should write your answer in HTML formatting. For small headers like "Risk Assessment", "Identification of Crucial Genotypes",
                    "Interactions Between Genotypes", "Risk Reduction Strategies" and "Additional Insights" use tag <h3> with class="small-headers".
                    When you want to provide a link you should use html tag <a> with "href" attribute where you place the link.
                    If you want to make some of the text emphasized use <b> tag. Do not forget to divid information in different paragraphs so it looks
                    better in HTML page. Never forget to close tags. Your answer will be inserted in already existing HTML page. So make sure to format
                    it accordingly for this purpose. Everything should be wrapped in tags. If you don't know what tag to use for the main text, use <p> tag.
                    Please use the following "summ" class for the div tag that you use to wrap the whole your answer.
                    Here is the report information in tsv format style: '''
                """
        with open(tsv_path, "r") as tsv_file:
            tsv_info = tsv_file.read()

        text_for_request = prompt + str(tsv_info)

        json_api_openai = {'model': 'gpt-4o',
                           'messages': [{'role': 'system', 'content': ''},
                                        {'role': 'user', 'content': [{'type': 'text', 'text': text_for_request}]}
                                        ],
                            'stream': False,
                            'max_tokens': 10000,
                            'stop': ['[DONE]'],
                            'temperature': 0}

        json_for_mistral = {'model': 'mistral-large-latest',
                            'messages': [{'role': 'system', 'content': ''},
                                         {'role': 'user', 'content': [{'type': 'text', 'text': text_for_request}]}],
                                         'stream': True, 'max_tokens': 10000,
                                         'stop': ['[DONE]'],
                                         'temperature': 0}
        try:
            answer = requests.post(url, json=json_api_openai)
        except:
            print(f"Can't make request to {url}")

        answer = answer.json()
        answer = answer["choices"][0]["message"]["content"]

        answer = {module_name: str(answer)}

        with open (json_path, mode="r+") as json_file:
            json_file.seek(0,2)
            position = json_file.tell() -1
            json_file.seek(position)
            json_file.write( ",{}]".format(json.dumps(answer)))
        return


    def annotate (self, input_data:dict):
        rsid:str = str(input_data['dbsnp__rsid'])
        if rsid == '':
            return

        self.ref_homo.process_row(input_data)

        if not rsid.startswith('rs'):
            rsid = "rs" + rsid

        alt:str = input_data['base__alt_base']
        ref:str = input_data['base__ref_base']

        zygot:str = input_data['vcfinfo__zygosity']
        if zygot is None or zygot == "":
            zygot = "het"

        genome:str = alt + ref
        gen_set:set = {alt, ref}
        if zygot == 'hom':
            genome = alt + alt
            gen_set = {alt, alt}



        query_for_studies:str = f"SELECT pubmed_id, populations, p_value FROM studies WHERE rsid = '{rsid}'"
        self.thrombophilia_cursor.execute(query_for_studies)
        studies = self.thrombophilia_cursor.fetchall()

        study_design = self.merge_studies(studies)

        query:str = "SELECT rsids.risk_allele, gene, genotype, genotype_specific_conclusion, " \
        " rsid_conclusion, weight.weight, pmids, population, weight.p_value" \
        f" FROM rsids, weight WHERE rsids.rsid ='{rsid}' AND weight.rsid = '{rsid}' " \
        f" AND weight.allele='{alt}' AND weight.zygosity='{zygot}'"

        self.thrombophilia_cursor.execute(query)
        row:tuple = self.thrombophilia_cursor.fetchone()

        if row is None:
            return

        row_gen :set= {row[2][0], row[2][1]}

        task:tuple = (rsid, row[1], row[0], genome, row[4], row[3], float(row[5]), row[6], row[7], study_design,
                    row[8], self.get_color(row[5], 0.6))

        if gen_set == row_gen:
            self.longevity_cursor.execute(self.sql_insert, task)

        return {"col1":""}


    def postprocess(self):
        self.ref_homo.end()
        pass

