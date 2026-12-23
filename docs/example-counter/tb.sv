// +edges=N sets the number of rising clock edges (6 without it).
module tb;
  logic clk = 1'b0;
  logic rst_n = 1'b0;
  logic en = 1'b0;
  logic done;
  int edges = 6;

  counter dut (.clk(clk), .rst_n(rst_n), .en(en), .done(done));

  initial begin
    void'($value$plusargs("edges=%d", edges));
    for (int i = 0; i < edges; i++) begin
      rst_n = i > 0;
      en = i > 1;
      #5 clk = 1'b1;
      #5 clk = 1'b0;
    end
    $finish;
  end
endmodule
